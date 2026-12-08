import os
from pathlib import Path
import tempfile
import unittest

from server.deploy.generate_config import domain_name, generate_production, generate_test, origin_value
from server.inbbi_server.main import load_config


class DeploymentConfigTests(unittest.TestCase):
    def test_production_config_matches_runtime_and_separates_admin(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = generate_production(directory, "auth.inbbi.kr", ["https://app.inbbi.kr"])
            root = Path(directory)
            config = load_config(root / "config/production.local.json")
            self.assertEqual(config["bindHost"], "0.0.0.0")
            self.assertEqual(config["trustedProxyIps"], ["172.30.0.2"])
            self.assertFalse(config["allowLocalDevelopment"])
            self.assertTrue(config["secureCookies"])
            self.assertTrue(config["databaseUrl"].startswith("postgresql+psycopg://inbbi_app:"))
            app = (root / ".secrets/production/postgres-app-password").read_text().strip()
            admin = (root / ".secrets/production/postgres-admin-password").read_text().strip()
            self.assertIn(app, config["databaseUrl"])
            self.assertNotIn(admin, config["databaseUrl"])
            self.assertNotEqual(app, admin)
            self.assertEqual(len(paths), 4)
            old = {path: (root / path).read_bytes() for path in paths}
            with self.assertRaises(ValueError):
                generate_production(directory, "auth.inbbi.kr", ["https://app.inbbi.kr"])
            self.assertEqual(old, {path: (root / path).read_bytes() for path in paths})

    def test_partial_existing_file_does_not_generate_other_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config").mkdir()
            (root / "config/production.local.json").write_text("preserve-me")
            with self.assertRaises(ValueError):
                generate_production(root, "auth.inbbi.kr", ["https://app.inbbi.kr"])
            self.assertFalse((root / ".secrets").exists())
            self.assertEqual((root / "config/production.local.json").read_text(), "preserve-me")

    def test_reject_examples_unsafe_origins_and_injection(self):
        for value in ("example.com", "api.example.org", "your-domain.com", "localhost", "127.0.0.1", "x.invalid", "x.test", "a.com\nEVIL=x", "https://api.inbbi.kr"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                domain_name(value)
        for value in ("http://app.inbbi.kr", "https://app.inbbi.kr/", "https://u:p@app.inbbi.kr", "https://app.inbbi.kr?x=1", "https://app.inbbi.kr:8443", "*"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                origin_value(value)

    def test_test_config_is_separate_loopback_and_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            generate_test(directory)
            root = Path(directory)
            config = load_config(root / "config/postgres-test.local.json")
            self.assertIn("@127.0.0.1:55432/inbbi_test", config["databaseUrl"])
            self.assertFalse((root / ".secrets/production").exists())
            with self.assertRaises(ValueError):
                generate_test(directory)

    @unittest.skipUnless(os.name == "posix", "POSIX mode/UID는 Ubuntu에서 검증")
    def test_config_file_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            generate_test(directory)
            self.assertEqual((Path(directory) / "config/postgres-test.local.json").stat().st_mode & 0o777, 0o600)

    def test_symlink_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as other:
            root = Path(directory)
            try:
                (root / ".secrets").symlink_to(other, target_is_directory=True)
            except OSError:
                self.skipTest("이 환경에 symlink 생성 권한 없음")
            with self.assertRaises(ValueError):
                generate_test(root)
            self.assertEqual(list(Path(other).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
