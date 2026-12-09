"""SQLite에서 명시 마이그레이션·legacy 보존·읽기 전용 시작을 확인한다."""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import String, create_engine, event, inspect, insert, select, text

from server.inbbi_server.api import ApiSettings, create_app
from server.inbbi_server.database import (
    HEAD, SchemaError, _alembic, check_schema, main, migration_state, session_metadata, upgrade_schema,
)
from server.inbbi_server.sessions import InvalidSession, SessionStore
from server.inbbi_server.iclass_courses import Course


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.url = "sqlite:///" + (Path(directory.name) / "sessions.sqlite").as_posix()
        self.engine = create_engine(self.url)
        self.addCleanup(self.engine.dispose)
        self.key = b"synthetic-test-identity-key-only-32-bytes"
        self.config_path = Path(directory.name) / "config.json"
        self.config_path.write_text(json.dumps({
            "databaseUrl": self.url, "identityKey": self.key.decode(),
            "allowLocalDevelopment": True,
        }), encoding="utf-8")

    def migrate(self, **kwargs):
        with self.engine.begin() as connection:
            upgrade_schema(connection, **kwargs)

    def store(self, **kwargs):
        store = SessionStore(self.url, self.key, **kwargs)
        self.addCleanup(store.close)
        return store

    def legacy(self):
        metadata = session_metadata()
        metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            connection.execute(insert(metadata.tables["auth_session_families"]), {
                "id": "legacy-family", "user_key": "u" * 64,
                "expires_at": 9999999999.0, "revoked": False,
            })
            connection.execute(insert(metadata.tables["auth_session_tokens"]), {
                "token_hash": hashlib.sha256(b"synthetic-legacy-token").hexdigest(),
                "family_id": "legacy-family", "kind": "access",
                "expires_at": 9999999999.0, "consumed": False,
            })

    def test_empty_production_start_rejects_without_creating_tables(self):
        with self.assertRaises(SchemaError):
            self.store(manage_schema=False)
        with self.engine.connect() as connection:
            self.assertEqual(inspect(connection).get_table_names(), [])

    def test_upgrade_is_versioned_idempotent_and_start_is_read_only(self):
        self.migrate()
        pair = self.store(manage_schema=False).issue("fixture-account")
        statements = []
        event.listen(self.engine, "before_cursor_execute",
                     lambda conn, cursor, statement, *args: statements.append(statement))
        with self.engine.begin() as connection:
            check_schema(connection)
            self.assertEqual(connection.execute(text(
                "SELECT version_num FROM alembic_version")).scalar_one(), HEAD)
        self.assertFalse(any(sql.lstrip().upper().startswith(("CREATE", "ALTER", "INSERT", "UPDATE", "DELETE"))
                             for sql in statements))
        self.migrate()
        self.store(manage_schema=False).authenticate(pair.access_token)

    def test_legacy_requires_explicit_adoption_and_preserves_rows(self):
        self.legacy()
        for operation in (self.migrate, lambda: self.store(),
                          lambda: self.store(manage_schema=False)):
            with self.assertRaises(SchemaError):
                operation()
        with self.engine.connect() as connection:
            self.assertNotIn("alembic_version", inspect(connection).get_table_names())
            before = connection.execute(text("SELECT * FROM auth_session_tokens")).all()
        self.migrate(adopt_existing=True)
        with self.engine.connect() as connection:
            self.assertEqual(before, connection.execute(text("SELECT * FROM auth_session_tokens")).all())
        self.assertEqual(self.store(manage_schema=False).authenticate("synthetic-legacy-token"), "u" * 64)

    def test_upgrade_from_version_one_preserves_existing_sessions(self):
        self.legacy()
        with self.engine.begin() as connection:
            command.stamp(_alembic(connection), "0001")
        with self.assertRaises(SchemaError):
            self.store(manage_schema=False)
        self.migrate()
        with self.engine.begin() as connection:
            self.assertIn("iclass_course_snapshots", inspect(connection).get_table_names())
        self.assertEqual(self.store(manage_schema=False).authenticate("synthetic-legacy-token"), "u" * 64)

    def test_preflight_classifies_schema_without_changing_it(self):
        with self.engine.begin() as connection:
            self.assertEqual(migration_state(connection), "empty")
        self.legacy()
        with self.engine.begin() as connection:
            self.assertEqual(migration_state(connection), "legacy_adoption_required")
            self.assertNotIn("alembic_version", inspect(connection).get_table_names())
            command.stamp(_alembic(connection), "0001")
            self.assertEqual(migration_state(connection), "upgrade_required")
        self.migrate()
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["preflight", "--config", str(self.config_path)]), 0)
        self.assertIn("current (target=0002)", out.getvalue())
        self.assertNotIn(str(self.config_path), out.getvalue())

    def test_preflight_does_not_create_a_missing_sqlite_file(self):
        database_file = self.config_path.with_name("sessions.sqlite")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["preflight", "--config", str(self.config_path)]), 1)
        self.assertFalse(database_file.exists())

    def test_preflight_uses_the_same_file_with_a_sqlite_uri(self):
        self.migrate()
        file_uri = self.config_path.with_name("sessions.sqlite").as_uri()
        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        config["databaseUrl"] = f"sqlite:///{file_uri}?mode=rwc&uri=true"
        self.config_path.write_text(json.dumps(config), encoding="utf-8")
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["preflight", "--config", str(self.config_path)]), 0)
        self.assertIn("current (target=0002)", output.getvalue())

    def test_api_restores_course_snapshot_after_server_restart(self):
        initial = self.store()
        pair = initial.issue("fixture-account")
        other = initial.issue("other-fixture")
        initial.course_snapshot_store().record(
            initial.authenticate(pair.access_token),
            (Course("7", "fixture course", "https://learn.inha.ac.kr/course/view.php?id=7"),),
        )
        initial.close()
        restarted = self.store(manage_schema=False)
        app = create_app(None, restarted, ApiSettings(), course_snapshots=restarted.course_snapshot_store())
        with TestClient(app) as client:
            course_uri = "/api/v1/courses"
            headers = {"Authorization": f"Bearer {pair.access_token}"}
            result = client.get(course_uri, headers=headers)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["status"], "ready")
            self.assertEqual([item["id"] for item in result.json()["items"]], ["7"])
            isolated = client.get(course_uri, headers={"Authorization": f"Bearer {other.access_token}"})
            self.assertEqual(isolated.json()["status"], "not_collected")
            self.assertEqual(client.post("/api/v1/auth/logout", json={"refreshToken": pair.refresh_token}).status_code, 204)
            self.assertEqual(client.get(course_uri, headers=headers).status_code, 401)

    def test_unknown_or_modified_legacy_schema_is_rejected(self):
        self.legacy()
        with self.engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE auth_session_tokens ADD COLUMN raw_login VARCHAR(100)")
        with self.assertRaises(SchemaError):
            self.migrate(adopt_existing=True)
        with self.engine.connect() as connection:
            self.assertNotIn("alembic_version", inspect(connection).get_table_names())
            self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM auth_session_tokens")).scalar_one(), 1)

    def test_index_and_type_changes_are_rejected(self):
        self.legacy()
        with self.engine.begin() as connection:
            connection.exec_driver_sql("DROP INDEX ix_auth_session_tokens_family_id")
        with self.assertRaises(SchemaError):
            self.migrate(adopt_existing=True)

    def test_mismatched_legacy_column_type_is_rejected(self):
        metadata = session_metadata()
        metadata.tables["auth_session_tokens"].c.kind.type = String(99)
        metadata.create_all(self.engine)
        with self.assertRaises(SchemaError):
            self.migrate(adopt_existing=True)
        with self.engine.connect() as connection:
            self.assertNotIn("alembic_version", inspect(connection).get_table_names())

    def test_unrelated_tables_are_never_adopted(self):
        self.legacy()
        with self.engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE unrelated_data (id INTEGER)")
            connection.exec_driver_sql("INSERT INTO unrelated_data VALUES (1)")
        with self.assertRaises(SchemaError):
            self.migrate(adopt_existing=True)
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(text("SELECT id FROM unrelated_data")).scalar_one(), 1)

    def test_explicit_postgres_setting_error_fails_instead_of_skipping(self):
        from server.tests.test_postgres_sessions import PostgresSessionsTests
        result = unittest.TestResult()
        test = PostgresSessionsTests("test_migration_restart_and_cleanup")
        with patch.dict("os.environ", {"INBBI_TEST_POSTGRES_CONFIG": ""}):
            test.run(result)
        self.assertEqual(len(result.skipped), 0)
        self.assertEqual(len(result.failures), 1)
        self.assertIn("PostgreSQL", result.failures[0][1])

    def test_cli_explicit_legacy_adoption(self):
        self.legacy()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["upgrade", "--config", str(self.config_path)]), 1)
            self.assertEqual(main(["upgrade", "--config", str(self.config_path),
                                   "--adopt-existing"]), 0)

    def test_unknown_version_and_tampered_head_fail_start(self):
        self.migrate()
        with self.engine.begin() as connection:
            connection.exec_driver_sql("UPDATE alembic_version SET version_num='unknown'")
        with self.assertRaises(SchemaError):
            self.store(manage_schema=False)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("UPDATE alembic_version SET version_num='0001'")
            connection.exec_driver_sql("ALTER TABLE auth_session_families ADD COLUMN unexpected INTEGER")
        with self.assertRaises(SchemaError):
            self.store(manage_schema=False)

    def test_cleanup_preserves_active_and_revoked_unexpired_replay_history(self):
        now = [1000.0]
        store = self.store(clock=lambda: now[0], refresh_ttl=100)
        expired = store.issue("expired")
        now[0] += 50
        active = store.issue("active")
        revoked = store.issue("revoked")
        rotated = store.rotate(revoked.refresh_token)
        store.revoke(revoked.refresh_token)
        now[0] += 50
        self.assertEqual(store.cleanup_expired(), 1)
        self.assertEqual(store.cleanup_expired(), 0)
        store.authenticate(active.access_token)
        with self.assertRaises(InvalidSession):
            store.authenticate(expired.access_token)
        with self.assertRaises(InvalidSession):
            store.rotate(rotated.refresh_token)
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM auth_session_families")).scalar_one(), 2)
            self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM auth_session_tokens")).scalar_one(), 6)
        now[0] += 50
        self.assertEqual(store.cleanup_expired(), 2)

    def test_cleanup_rolls_back_both_deletes_on_failure(self):
        now = [1000.0]
        store = self.store(clock=lambda: now[0], refresh_ttl=10)
        store.issue("fixture")
        now[0] += 10

        def fail_delete(connection, cursor, statement, *args):
            if statement.startswith("DELETE FROM auth_session_families"):
                raise RuntimeError("synthetic transaction failure")

        event.listen(store._engine, "before_cursor_execute", fail_delete)
        with self.assertRaises(RuntimeError):
            store.cleanup_expired()
        event.remove(store._engine, "before_cursor_execute", fail_delete)
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM auth_session_tokens")).scalar_one(), 2)
            self.assertEqual(connection.execute(text("SELECT COUNT(*) FROM auth_session_families")).scalar_one(), 1)

    def test_cli_upgrade_check_cleanup_and_safe_failure(self):
        for action in ("upgrade", "check", "cleanup"):
            with redirect_stdout(io.StringIO()) as output:
                code = main([action, "--config", str(self.config_path)])
            self.assertEqual(code, 0)
            self.assertNotIn(self.key.decode(), output.getvalue())
            self.assertNotIn(self.url, output.getvalue())
        self.config_path.write_text("invalid-secret-fixture", encoding="utf-8")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["check", "--config", str(self.config_path)]), 1)
        self.assertNotIn("invalid-secret-fixture", output.getvalue())


if __name__ == "__main__":
    unittest.main()
