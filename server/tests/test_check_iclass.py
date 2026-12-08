import unittest
import asyncio
import threading
from unittest.mock import patch

from server.inbbi_server.check_iclass import read_credentials, read_observation, safe_report, save_report


class LocalDiagnosticTest(unittest.TestCase):
    def test_noninteractive_credentials_rejected(self):
        with patch("sys.stdin.isatty", return_value=False):
            with self.assertRaises(ValueError):
                read_credentials()

    def test_report_only_includes_allowlisted_boolean_signals(self):
        report = safe_report("success", {"logout_link": True, "password": "private"})
        self.assertNotIn("private", str(report))
        self.assertNotIn("password", str(report))
        self.assertFalse(report["automatic_authentication_verified"])
        self.assertTrue(report["signals"]["logout_link"])

    def test_credentials_are_not_echoed(self):
        with patch("sys.stdin.isatty", return_value=True):
            with patch("getpass.getpass", side_effect=["test-user", "test-secret"]) as prompt:
                self.assertEqual(read_credentials(), ("test-user", "test-secret"))
                self.assertEqual(prompt.call_count, 2)

    def test_saved_report_excludes_raw_identity_and_unknown_fields(self):
        report = {"observation": "success", "password": "private-value", "signals": {},
                  "identity_check": {"candidate_sources": ["notification_userid", "private-value"],
                                     "user_id": "private-value", "identity_present": True}}
        with patch("pathlib.Path.mkdir"):
            with patch("pathlib.Path.write_text") as write:
                save_report(report)
                payload = write.call_args.args[0]
                self.assertNotIn("private-value", payload)
                self.assertNotIn('"password"', payload)
                self.assertNotIn('"user_id"', payload)

    def test_unknown_observation_is_not_echoed(self):
        self.assertEqual(safe_report("private-value", {})["observation"], "unknown")


class ObservationInputTest(unittest.IsolatedAsyncioTestCase):
    async def test_input_result_delivered(self):
        result = await read_observation("prompt", reader=lambda prompt: "s")
        self.assertEqual(result, "s")

    async def test_cancel_does_not_wait_for_input_thread(self):
        release = threading.Event()
        started = threading.Event()

        def reader(prompt):
            started.set()
            release.wait(2)
            return "u"

        task = asyncio.create_task(read_observation("prompt", reader=reader))
        try:
            async with asyncio.timeout(1):
                while not started.is_set():
                    await asyncio.sleep(.01)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        finally:
            release.set()
