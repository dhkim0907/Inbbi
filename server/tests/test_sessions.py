"""실계정·외부 서비스 없이 SQLite로 세션 계약을 확인한다."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
from pathlib import Path
import tempfile
import threading
import unittest

from sqlalchemy import create_engine, text

from server.inbbi_server.sessions import InvalidSession, SessionStore


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.url = "sqlite:///" + (Path(self.directory.name) / "sessions.db").as_posix()
        self.now = 1000.0
        self.key = b"test-only-identity-key-32-bytes-long"
        self.store = self.new_store()
        self.addCleanup(self.directory.cleanup)
        self.addCleanup(self.store.close)

    def new_store(self, **kwargs):
        return SessionStore(self.url, self.key, clock=lambda: self.now, **kwargs)

    def test_exact_identity_is_stable_pseudonymous_and_isolated(self):
        first = self.store.issue("Student-A")
        second = self.store.issue("Student-A")
        different = self.store.issue("student-a")
        expected = hmac.new(self.key, b"Student-A", hashlib.sha256).hexdigest()
        self.assertEqual(self.store.authenticate(first.access_token), expected)
        self.assertEqual(self.store.authenticate(second.access_token), expected)
        self.assertNotEqual(self.store.authenticate(different.access_token), expected)
        self.assertNotEqual(first.access_token, second.access_token)
        self.assertNotEqual(first.refresh_token, first.access_token)
        self.assertGreaterEqual(len(first.access_token), 43)
        self.assertEqual(first.expires_in, 900)

    def test_refresh_rotation_and_replay_revokes_only_its_family(self):
        first = self.store.issue("account-a")
        independent = self.store.issue("account-a")
        other_user = self.store.issue("account-b")
        rotated = self.store.rotate(first.refresh_token)
        self.assertEqual(self.store.authenticate(first.access_token),
                         self.store.authenticate(rotated.access_token))
        with self.assertRaises(InvalidSession):
            self.store.rotate(first.refresh_token)
        for token in (first.access_token, rotated.access_token):
            with self.assertRaises(InvalidSession):
                self.store.authenticate(token)
        with self.assertRaises(InvalidSession):
            self.store.rotate(rotated.refresh_token)
        self.store.authenticate(independent.access_token)
        self.store.authenticate(other_user.access_token)

    def test_access_expiry_boundary_does_not_expire_refresh(self):
        pair = self.store.issue("account-a")
        self.now += 899
        self.store.authenticate(pair.access_token)
        self.now += 1
        with self.assertRaises(InvalidSession):
            self.store.authenticate(pair.access_token)
        self.store.authenticate(self.store.rotate(pair.refresh_token).access_token)

    def test_absolute_refresh_deadline_is_not_extended(self):
        pair = self.store.issue("account-a")
        self.now += 604799
        rotated = self.store.rotate(pair.refresh_token)
        self.assertEqual(rotated.expires_in, 1)
        self.store.authenticate(rotated.access_token)
        self.now += 1
        with self.assertRaises(InvalidSession):
            self.store.rotate(rotated.refresh_token)
        with self.assertRaises(InvalidSession):
            self.store.authenticate(rotated.access_token)

    def test_old_refresh_logout_is_idempotent_and_revokes_access(self):
        pair = self.store.issue("account-a")
        rotated = self.store.rotate(pair.refresh_token)
        for token in (pair.refresh_token, pair.refresh_token, "unknown", ""):
            self.store.revoke(token)
        for token in (pair.access_token, rotated.access_token):
            with self.assertRaises(InvalidSession):
                self.store.authenticate(token)
        with self.assertRaises(InvalidSession):
            self.store.rotate(rotated.refresh_token)

    def test_tokens_cannot_be_used_as_another_token_kind(self):
        pair = self.store.issue("account-a")
        with self.assertRaises(InvalidSession):
            self.store.authenticate(pair.refresh_token)
        with self.assertRaises(InvalidSession):
            self.store.rotate(pair.access_token)
        self.store.revoke(pair.access_token)
        self.store.authenticate(pair.access_token)

    def test_persistence_across_restart_and_replay_after_restart(self):
        pair = self.store.issue("account-a")
        user = self.store.authenticate(pair.access_token)
        rotated = self.store.rotate(pair.refresh_token)
        self.store.close()
        restarted = self.new_store()
        self.addCleanup(restarted.close)
        self.assertEqual(restarted.authenticate(rotated.access_token), user)
        with self.assertRaises(InvalidSession):
            restarted.rotate(pair.refresh_token)
        with self.assertRaises(InvalidSession):
            restarted.authenticate(rotated.access_token)

    def test_database_has_only_token_hashes_and_no_login_id(self):
        login = "synthetic-raw-account-name"
        pair = self.store.issue(login)
        engine = create_engine(self.url)
        try:
            with engine.connect() as connection:
                rows = connection.execute(text("SELECT * FROM auth_session_tokens")).mappings().all()
                families = connection.execute(text("SELECT * FROM auth_session_families")).mappings().all()
            hashes = {row["token_hash"] for row in rows}
            self.assertEqual(hashes, {hashlib.sha256(value.encode()).hexdigest()
                                     for value in (pair.access_token, pair.refresh_token)})
            serialized = repr(rows) + repr(families)
            for secret in (login, pair.access_token, pair.refresh_token):
                self.assertNotIn(secret, serialized)
                self.assertNotIn(secret, repr(pair))
        finally:
            engine.dispose()

    def test_concurrent_rotation_across_stores_is_atomic(self):
        pair = self.store.issue("account-a")
        second_store = self.new_store()
        self.addCleanup(second_store.close)
        barrier = threading.Barrier(2)

        def rotate(store):
            barrier.wait(timeout=5)
            try:
                return store.rotate(pair.refresh_token)
            except InvalidSession:
                return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(rotate, store)
                       for store in (self.store, second_store)]
            results = [future.result(timeout=10) for future in futures]
        winners = [result for result in results if result is not None]
        self.assertEqual(len(winners), 1)
        # 2번째 요청의 재사용 감지로 먼저 받은 새 토큰도 폐기된다.
        with self.assertRaises(InvalidSession):
            self.store.authenticate(winners[0].access_token)
        with self.assertRaises(InvalidSession):
            self.store.rotate(winners[0].refresh_token)

    def test_invalid_inputs_and_configurations(self):
        for token in ("", "unknown", "x" * 513, "\ud800", None):
            with self.assertRaises(InvalidSession):
                self.store.authenticate(token)
            with self.assertRaises(InvalidSession):
                self.store.rotate(token)
        for login in ("", "한글", None):
            with self.assertRaises(ValueError):
                self.store.issue(login)
        for key in (b"short", "x" * 32):
            with self.assertRaises(ValueError):
                SessionStore(self.url, key)
        for value in (0, -1, True, 0.5):
            with self.assertRaises(ValueError):
                self.new_store(access_ttl=value)


if __name__ == "__main__":
    unittest.main()
