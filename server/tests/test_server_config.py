import json
from pathlib import Path
import tempfile
import unittest

from server.inbbi_server.main import load_config


class ConfigTest(unittest.TestCase):
    def validate(self, **changes):
        data = {"identityKey": "fixture-key-" * 4,
                "databaseUrl": "postgresql+psycopg://localhost/test",
                "allowedOrigins": ["https://app.example"], **changes}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return load_config(path)

    def test_production_requires_secure_cookie(self):
        with self.assertRaises(ValueError):
            self.validate(secureCookies=False)

    def test_remote_insecure_origin_rejected_even_in_local_mode(self):
        with self.assertRaises(ValueError):
            self.validate(allowLocalDevelopment=True, allowedOrigins=["http://remote.example"])

    def test_wildcard_and_path_origins_rejected(self):
        for origin in ("*", "https://example/path", "https://user@example", "https://example/#x"):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                self.validate(allowedOrigins=[origin])

    def test_short_key_and_sqlite_production_rejected(self):
        for change in ({"identityKey": "short"}, {"databaseUrl": "sqlite:///test.sqlite"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.validate(**change)

    def test_explicit_loopback_development(self):
        self.validate(allowLocalDevelopment=True, secureCookies=False,
                      databaseUrl="sqlite:///test.sqlite", allowedOrigins=["http://localhost:8080"])

    def test_valid_production(self):
        self.validate()

    def test_local_cannot_bind_publicly(self):
        with self.assertRaises(ValueError):
            self.validate(allowLocalDevelopment=True, bindHost="0.0.0.0")

    def test_only_specific_proxy_ips_are_trusted(self):
        self.validate(bindHost="0.0.0.0", trustedProxyIps=["172.30.0.2"])
        for proxy in ("*", "0.0.0.0", "0.0.0.0/0", "proxy.example", "224.0.0.1"):
            with self.subTest(proxy=proxy), self.assertRaises(ValueError):
                self.validate(trustedProxyIps=[proxy])

    def test_installed_browser_channel_is_local_only(self):
        self.validate(allowLocalDevelopment=True, browserChannel="msedge")
        for change in ({"browserChannel": "msedge"},
                       {"allowLocalDevelopment": True, "browserChannel": "arbitrary"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.validate(**change)
