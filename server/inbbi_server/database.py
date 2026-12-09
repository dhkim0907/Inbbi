"""명시적 스키마 변경과 비밀 값을 출력하지 않는 DB 관리 CLI."""

import argparse
from pathlib import Path
import sqlite3

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import (
    Boolean, Column, Float, ForeignKey, MetaData, String, Table, Text,
    create_engine, inspect,
)
from sqlalchemy.engine import make_url


SESSION_REVISION = "0001"
HEAD = "0002"


class SchemaError(RuntimeError):
    """버전 또는 구조가 지원하는 세션 스키마와 다름."""


def session_metadata():
    metadata = MetaData()
    Table("auth_session_families", metadata,
          Column("id", String(64), primary_key=True),
          Column("user_key", String(64), nullable=False),
          Column("expires_at", Float, nullable=False),
          Column("revoked", Boolean, nullable=False))
    Table("auth_session_tokens", metadata,
          Column("token_hash", String(64), primary_key=True),
          Column("family_id", String(64), ForeignKey("auth_session_families.id"),
                 nullable=False, index=True),
          Column("kind", String(7), nullable=False),
          Column("expires_at", Float, nullable=False),
          Column("consumed", Boolean, nullable=False))
    return metadata


def snapshot_metadata():
    metadata = MetaData()
    Table("iclass_course_snapshots", metadata,
          Column("user_key", String(64), primary_key=True),
          Column("generation", String(32), nullable=False),
          Column("payload", Text, nullable=False),
          Column("expires_at", Float, nullable=False, index=True))
    return metadata


def _exact_structure(connection, *, revision=HEAD):
    inspector = inspect(connection)
    expected = session_metadata()
    if revision == HEAD:
        for table in snapshot_metadata().tables.values():
            table.to_metadata(expected)
    tables = set(inspector.get_table_names())
    if (tables - {"alembic_version"} != set(expected.tables)
            or inspector.get_view_names()):
        raise SchemaError("세션 스키마 구조가 일치하지 않습니다.")
    for name, table in expected.tables.items():
        columns = {column["name"]: column for column in inspector.get_columns(name)}
        if set(columns) != set(table.c.keys()):
            raise SchemaError("세션 컬럼 구조가 일치하지 않습니다.")
        for column in table.c:
            actual = columns[column.name]
            kind = actual["type"]
            valid_type = (
                isinstance(column.type, Text) and isinstance(kind, Text)
                or isinstance(column.type, String) and not isinstance(column.type, Text)
                and isinstance(kind, String) and not isinstance(kind, Text)
                and column.type.length == kind.length
                or isinstance(column.type, Float) and isinstance(kind, Float)
                and (connection.dialect.name != "postgresql"
                     or kind.precision in (None, 53))
                or isinstance(column.type, Boolean) and isinstance(kind, Boolean)
            )
            if (not valid_type or actual["nullable"] != column.nullable
                    or actual.get("default") is not None
                    or actual.get("computed") is not None
                    or actual.get("identity") is not None):
                raise SchemaError("세션 컬럼 속성이 일치하지 않습니다.")
        pk = inspector.get_pk_constraint(name).get("constrained_columns", [])
        if pk != [column.name for column in table.primary_key]:
            raise SchemaError("세션 기본 키가 일치하지 않습니다.")
        foreign_keys = inspector.get_foreign_keys(name)
        if name == "auth_session_tokens":
            if len(foreign_keys) != 1:
                raise SchemaError("세션 외래 키가 일치하지 않습니다.")
            fk = foreign_keys[0]
            if (fk["constrained_columns"] != ["family_id"]
                    or fk["referred_table"] != "auth_session_families"
                    or fk.get("referred_schema") not in (None, inspector.default_schema_name)
                    or fk["referred_columns"] != ["id"]
                    or fk.get("options")):
                raise SchemaError("세션 외래 키가 일치하지 않습니다.")
        elif foreign_keys:
            raise SchemaError("예상하지 않은 세션 외래 키입니다.")
        indexes = inspector.get_indexes(name)
        expected_indexes = {
            "auth_session_tokens": [("ix_auth_session_tokens_family_id", ("family_id",), False)],
            "iclass_course_snapshots": [("ix_iclass_course_snapshots_expires_at", ("expires_at",), False)],
        }.get(name, [])
        if sorted((item["name"], tuple(item["column_names"]), bool(item["unique"]))
                  for item in indexes) != expected_indexes:
            raise SchemaError("세션 인덱스가 일치하지 않습니다.")
        if any(any(item.get("dialect_options", {}).values()) for item in indexes):
            raise SchemaError("예상하지 않은 세션 인덱스 옵션입니다.")
        if inspector.get_unique_constraints(name) or inspector.get_check_constraints(name):
            raise SchemaError("예상하지 않은 세션 제약 조건입니다.")


def check_schema(connection):
    if MigrationContext.configure(connection).get_current_heads() != (HEAD,):
        raise SchemaError("DB 마이그레이션을 먼저 적용하세요.")
    _exact_structure(connection)


def _alembic(connection):
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
    config.attributes["connection"] = connection
    return config


def migration_state(connection):
    tables = set(inspect(connection).get_table_names())
    heads = MigrationContext.configure(connection).get_current_heads()
    if heads == (HEAD,):
        check_schema(connection)
        return "current"
    if heads == (SESSION_REVISION,):
        _exact_structure(connection, revision=SESSION_REVISION)
        return "upgrade_required"
    elif heads:
        raise SchemaError("지원하지 않는 DB 마이그레이션 버전입니다.")
    if tables - {"alembic_version"} or inspect(connection).get_view_names():
        _exact_structure(connection, revision=SESSION_REVISION)
        return "legacy_adoption_required"
    return "empty"


def upgrade_schema(connection, *, adopt_existing=False):
    state = migration_state(connection)
    if state == "current":
        return
    if state == "legacy_adoption_required":
        if not adopt_existing:
            raise SchemaError("기존 DB 채택에는 --adopt-existing이 필요합니다.")
        command.stamp(_alembic(connection), SESSION_REVISION)
    command.upgrade(_alembic(connection), "head")
    check_schema(connection)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Inbbi DB 관리 (비밀 값 출력 없음)")
    parser.add_argument("action", choices=("preflight", "upgrade", "check", "cleanup"))
    parser.add_argument("--config", required=True)
    parser.add_argument("--adopt-existing", action="store_true")
    args = parser.parse_args(argv)
    if args.adopt_existing and args.action != "upgrade":
        parser.error("--adopt-existing은 upgrade에만 사용할 수 있습니다.")
    engine = None
    try:
        from .main import load_config
        config = load_config(args.config)
        if args.action == "cleanup":
            from .sessions import SessionStore
            store = SessionStore(config["databaseUrl"], config["identityKey"].encode(),
                                 manage_schema=False)
            try:
                count = store.cleanup_expired()
                expired_snapshots = store.course_snapshot_store().cleanup_expired()
            finally:
                store.close()
            print(f"만료 세션 정리 완료: {count}개 family")
            print(f"만료 I-Class 수집 결과 정리 완료: {expired_snapshots}개")
        elif args.action == "preflight":
            url = make_url(config["databaseUrl"])
            options = {"hide_parameters": True}
            if url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
                if url.query.get("uri", "").lower() in ("true", "1"):
                    if not url.database.startswith("file:"):
                        raise SchemaError("SQLite URI에는 file: 스킴이 필요합니다.")
                    url = url.update_query_dict({"mode": "ro"})
                else:
                    read_only_uri = Path(url.database).resolve().as_uri() + "?mode=ro"
                    options["creator"] = lambda: sqlite3.connect(read_only_uri, uri=True)
            engine = create_engine(url, **options)
            with engine.begin() as connection:
                if connection.dialect.name == "postgresql":
                    connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                print(f"DB 마이그레이션 사전 검사: {migration_state(connection)} (target={HEAD})")
        else:
            engine = create_engine(config["databaseUrl"], hide_parameters=True)
            with engine.begin() as connection:
                if args.action == "upgrade":
                    upgrade_schema(connection, adopt_existing=args.adopt_existing)
                else:
                    check_schema(connection)
            print("DB 스키마 검사/적용 완료.")
        return 0
    except Exception:
        print("DB 작업 실패. 설정·연결·스키마 상태를 확인하세요. 비밀 값은 출력하지 않습니다.")
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
