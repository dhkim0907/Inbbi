"""명시 지정한 비운영 PostgreSQL에서만 실행하는 격리 schema 통합 검사.

INBBI_TEST_POSTGRES_CONFIG에 테스트 전용 JSON 파일을 지정한다. 운영 DB 사용 금지.
미지정은 skip, 지정한 파일/연결/스키마 생성 권한 오류는 실패다. 비밀 값은 출력하지 않는다.
"""
import os
import unittest
import uuid

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from server.inbbi_server.database import SchemaError, check_schema, session_metadata, upgrade_schema
from server.inbbi_server.main import load_config
from server.inbbi_server.sessions import InvalidSession, SessionStore
from server.tests import test_sessions as session_suite


class PostgresSessionsTests(session_suite.SessionTests):
    def setUp(self):
        if "INBBI_TEST_POSTGRES_CONFIG" not in os.environ:
            self.skipTest("테스트 전용 PostgreSQL 설정 미지정 (실DB 미검증)")
        self.admin = None
        self.schema = None
        self.schema_created = False
        try:
            config = load_config(os.environ["INBBI_TEST_POSTGRES_CONFIG"])
            url = make_url(config["databaseUrl"])
            if url.drivername != "postgresql+psycopg":
                raise ValueError("PostgreSQL test database required")
            # 조작 가능한 사용자 schema명 대신 직접 만든 UUID만 DDL에 사용한다.
            self.admin = create_engine(url, hide_parameters=True)
            self.schema = "inbbi_test_" + uuid.uuid4().hex
            with self.admin.begin() as connection:
                connection.execute(CreateSchema(self.schema))
            self.schema_created = True
            options = url.query.get("options", "")
            isolated_url = url.update_query_dict({
                "options": (options + " -csearch_path=" + self.schema).strip(),
            })
            self.url = isolated_url.render_as_string(hide_password=False)
            self.key = config["identityKey"].encode()
            self.now = 1000.0
            self.store = self.new_store()
        except Exception:
            self._remove_schema()
            raise AssertionError("지정된 PostgreSQL 테스트 설정·연결·격리 schema 준비 실패") from None
        self.addCleanup(self._remove_schema)
        self.addCleanup(self.store.close)

    def _remove_schema(self):
        if self.admin is not None:
            try:
                if self.schema_created:
                    with self.admin.begin() as connection:
                        connection.execute(DropSchema(self.schema, cascade=True))
            except Exception:
                raise AssertionError("PostgreSQL 테스트 schema 정리 실패") from None
            finally:
                self.admin.dispose()

    def test_migration_restart_and_cleanup(self):
        pair = self.store.issue("synthetic-pg-account")
        self.store.close()
        engine = create_engine(self.url, hide_parameters=True)
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            upgrade_schema(connection)
            check_schema(connection)
            self.assertEqual(set(inspect(connection).get_table_names()),
                             {"auth_session_families", "auth_session_tokens", "alembic_version"})
        restarted = SessionStore(self.url, self.key, manage_schema=False,
                                 clock=lambda: self.now)
        self.addCleanup(restarted.close)
        restarted.authenticate(pair.access_token)
        self.now += 604800
        self.assertEqual(restarted.cleanup_expired(), 1)
        with engine.connect() as connection:
            for table in session_metadata().tables.values():
                self.assertEqual(connection.execute(select(table)).all(), [])
        with self.assertRaises(InvalidSession):
            restarted.rotate(pair.refresh_token)

    def test_legacy_adoption_preserves_session_rows(self):
        pair = self.store.issue("synthetic-legacy-pg-account")
        user_key = self.store.authenticate(pair.access_token)
        self.store.close()
        engine = create_engine(self.url, hide_parameters=True)
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            # 자기 UUID schema의 버전 메타데이터만 제거해 기존 무버전 DB를 재현한다.
            connection.exec_driver_sql("DROP TABLE alembic_version")
        with self.assertRaises(SchemaError), engine.begin() as connection:
            upgrade_schema(connection)
        with engine.begin() as connection:
            upgrade_schema(connection, adopt_existing=True)
        restarted = SessionStore(self.url, self.key, manage_schema=False,
                                 clock=lambda: self.now)
        self.addCleanup(restarted.close)
        self.assertEqual(restarted.authenticate(pair.access_token), user_key)


if __name__ == "__main__":
    unittest.main()
