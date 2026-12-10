"""Windows local-launcher credential persistence and safe failure checks."""
import importlib
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@unittest.skipUnless(sys.platform == "win32", "Windows-only local launcher")
class LocalPreviewConfiguration(unittest.TestCase):
    def setUp(self):
        self.launcher = importlib.import_module("local_preview")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.config = Path(temporary.name) / ".local-preview.json"
        self.code = secrets.token_hex(6)
        p = patch.object(self.launcher, "CONFIG", self.config)
        p.start()
        self.addCleanup(p.stop)

    def test_first_configuration_retries_control_key_and_short_input(self):
        with patch.object(self.launcher, "check_config_ignored"), patch(
            "builtins.input", side_effect=["\x16", "short", "  " + self.code + "  "]
        ) as prompt:
            self.assertEqual(self.launcher.configure_local_code(), self.code)
        self.assertEqual(prompt.call_count, 3)
        self.assertEqual(json.loads(self.config.read_text())["access_code"], self.code)
        self.assertFalse(self.config.with_name(self.config.name + ".tmp").exists())

    def test_missing_file_configures_once_then_loads_without_input(self):
        with patch.object(self.launcher, "check_config_ignored"), patch(
            "builtins.input", return_value=self.code
        ) as prompt:
            self.assertEqual(self.launcher.load_local_code(), self.code)
            self.assertEqual(self.launcher.load_local_code(), self.code)
        prompt.assert_called_once()

    def test_local_file_takes_precedence_over_inherited_cloud_code(self):
        self.config.write_text(json.dumps({"version": 1, "access_code": self.code}))
        with patch.object(self.launcher, "check_config_ignored"), patch.dict(
            os.environ, {"VUI_ACCESS_CODE": secrets.token_hex(12)}
        ), patch("builtins.input", side_effect=AssertionError("Unexpected prompt")):
            self.assertEqual(self.launcher.load_local_code(), self.code)

    def test_invalid_file_is_not_overwritten_or_echoed(self):
        self.config.write_text(self.code)
        with patch.object(self.launcher, "check_config_ignored"):
            with self.assertRaises(RuntimeError) as error:
                self.launcher.load_local_code()
        self.assertNotIn(self.code, str(error.exception))
        self.assertIn("--configure", str(error.exception))
        self.assertEqual(self.config.read_text(), self.code)

    def test_tracked_or_unignored_config_is_rejected(self):
        for tracked, ignored in ((0, 0), (1, 1), (128, 0)):
            with self.subTest(tracked=tracked, ignored=ignored), patch.object(
                self.launcher, "find_git", return_value=Path("git.exe")
            ), patch.object(
                self.launcher.subprocess, "run",
                side_effect=[Mock(returncode=tracked), Mock(returncode=ignored)]
            ):
                with self.assertRaises(RuntimeError):
                    self.launcher.check_config_ignored()

    def test_successful_launcher_exits_without_extra_enter(self):
        with patch.object(sys, "argv", ["local_preview.py", "--no-browser"]), patch.object(
            self.launcher, "launch"
        ) as launch, patch("builtins.input", side_effect=AssertionError("Unexpected pause")):
            self.assertEqual(self.launcher.main(), 0)
        launch.assert_called_once_with(True, False)


if __name__ == "__main__":
    unittest.main()
