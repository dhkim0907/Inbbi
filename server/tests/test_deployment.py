"""컨테이너 실행 없이 검증하는 배포 계약과 비밀 설정 생성."""

from contextlib import redirect_stdout
from importlib.metadata import version
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

import yaml

from server.deploy.generate_config import generate_production
from server.inbbi_server.main import load_config


ROOT = Path(__file__).resolve().parents[2]


class DeploymentTest(unittest.TestCase):
    def test_secret_generator_matches_runtime_and_does_not_print_values(self):
        with tempfile.TemporaryDirectory() as directory:
            output = StringIO()
            with redirect_stdout(output):
                generate_production(directory, "api.inbbi.dev", ["https://app.inbbi.dev"])
            config = load_config(Path(directory) / "config/production.local.json")
            self.assertFalse(config["allowLocalDevelopment"])
            self.assertTrue(config["secureCookies"])
            self.assertEqual(config["trustedProxyIps"], ["172.30.0.2"])
            self.assertEqual(output.getvalue(), "")
            self.assertTrue("inbbi_app:" in config["databaseUrl"])
            self.assertTrue("inbbi_admin:" not in config["databaseUrl"])

    def test_generator_never_overwrites_existing_identity_key(self):
        with tempfile.TemporaryDirectory() as directory:
            generate_production(directory, "api.inbbi.dev", ["https://app.inbbi.dev"])
            path = Path(directory) / "config/production.local.json"
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                generate_production(directory, "api.inbbi.dev", ["https://app.inbbi.dev"])
            self.assertTrue(path.read_bytes() == before)

    def test_example_domain_cannot_be_used_as_live_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                generate_production(directory, "api.example.com", ["https://app.example.com"])
            self.assertFalse((Path(directory) / "config/production.local.json").exists())

    def test_only_proxy_exposes_public_ports_and_app_uses_file_secrets(self):
        compose = yaml.safe_load((ROOT / "server/deploy/compose.yaml").read_text(encoding="utf-8"))
        services = compose["services"]
        self.assertFalse(services["api"].get("ports"))
        self.assertFalse(services["db"].get("ports"))
        self.assertTrue(services["proxy"].get("ports"))
        self.assertIn("server_config", services["api"]["secrets"])
        for service in services.values():
            self.assertFalse(service.get("privileged", False))
            self.assertNotIn("SYS_ADMIN", service.get("cap_add", []))
        self.assertIn("POSTGRES_PASSWORD_FILE", services["db"]["environment"])
        self.assertNotIn("POSTGRES_PASSWORD", services["db"]["environment"])

    def test_browser_package_and_image_versions_match(self):
        dockerfile = (ROOT / "server/Dockerfile").read_text(encoding="utf-8")
        self.assertIn("python:v" + version("playwright") + "-resolute", dockerfile)
        self.assertIn("USER 1000:1000", dockerfile)
        copies = [line for line in dockerfile.splitlines() if line.startswith("COPY ")]
        self.assertTrue(copies)
        self.assertTrue(all(line.startswith("COPY server/") for line in copies))
        self.assertTrue(all(".secrets" not in line and "config/" not in line for line in copies))
