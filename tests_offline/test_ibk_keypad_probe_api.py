"""Credential-free keypad API/CLI contracts using mocked probes, no bank I/O."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
from types import ModuleType
import unittest
from unittest.mock import MagicMock, patch

from simple_bank_korea import ibk
from simple_bank_korea.ibk import __main__ as cli, crawler
from simple_bank_korea.ibk.errors import (
    AuthenticationError,
    AuthenticationPaused,
    BrowserInteractionError,
    ConfigurationError,
    RunAlreadyActive,
)


RECOGNIZED = {"status": "keypad_recognized", "credentials_submitted": False}


class KeypadProbeAPITests(unittest.TestCase):
    def setUp(self):
        # The implementation module remains lazy: these contracts exercise its
        # public boundary without loading image recognition or opening a browser.
        module_name = "simple_bank_korea.ibk.keypad_probe"
        module = ModuleType(module_name)
        self.probe = MagicMock(return_value=dict(RECOGNIZED))
        module.inspect_keypad = self.probe
        modules = patch.dict(sys.modules, {module_name: module})
        modules.start()
        self.addCleanup(modules.stop)

    def test_export_and_default_gui_temporary_profile(self):
        self.assertIn("diagnose_keypad", ibk.__all__)
        result = ibk.diagnose_keypad()
        self.assertIs(result, self.probe.return_value)
        self.probe.assert_called_once()
        options = self.probe.call_args.args[0]
        self.assertFalse(options.headless)
        self.assertIsNone(options.profile_dir)
        self.assertEqual(options.timeout, 45)
        self.assertIsNone(options.binary)
        self.assertIsNone(options.driver_path)
        self.assertEqual(self.probe.call_args.kwargs, {
            "field": "password", "observe_seconds": 15, "image_path": None,
        })

    def test_browser_and_probe_options_forwarded_without_credentials_or_query(self):
        image_path = Path("synthetic-keypad.png")
        with patch.object(crawler, "personal_credentials") as credentials, \
                patch.object(crawler, "collect_snapshot") as collect, \
                patch.object(crawler, "doctor") as doctor:
            result = ibk.diagnose_keypad(
                headless=True, profile_dir="synthetic-profile", timeout=30,
                chrome_binary="/synthetic/chrome", driver_path="/synthetic/chromedriver",
                field="birthday", observe_seconds=2.5, image_path=image_path,
            )
            credentials.assert_not_called()
            collect.assert_not_called()
            doctor.assert_not_called()
        self.assertIs(result, self.probe.return_value)
        options = self.probe.call_args.args[0]
        self.assertTrue(options.headless)
        self.assertEqual(options.profile_dir, Path("synthetic-profile"))
        self.assertEqual(options.timeout, 30)
        self.assertEqual(options.binary, "/synthetic/chrome")
        self.assertEqual(options.driver_path, "/synthetic/chromedriver")
        self.probe.assert_called_once_with(
            options, field="birthday", observe_seconds=2.5, image_path=image_path,
        )

    def test_client_uses_existing_options_and_forwards_diagnostic_settings(self):
        client = ibk.IBKClient(headless=True, profile_dir="synthetic-profile", timeout=20)
        result = client.diagnose_keypad(field="birthday", observe_seconds=3, image_path="keypad.png")
        self.assertIs(result, self.probe.return_value)
        self.probe.assert_called_once_with(
            client.options, field="birthday", observe_seconds=3, image_path="keypad.png",
        )

    def test_public_diagnostic_rejects_credential_arguments(self):
        client = ibk.IBKClient()
        for call in (ibk.diagnose_keypad, client.diagnose_keypad):
            for name in ("bank_num", "birthday", "password"):
                with self.subTest(api=call.__qualname__, argument=name), self.assertRaises(TypeError):
                    call(**{name: "synthetic"})
        self.probe.assert_not_called()

    def test_active_operation_blocks_diagnosis_before_probe(self):
        client = ibk.IBKClient()
        with client._operation():
            with self.assertRaises(RunAlreadyActive):
                client.diagnose_keypad()
        self.probe.assert_not_called()
        self.assertEqual(client.diagnose_keypad()["status"], "keypad_recognized")

    def test_probe_runs_under_client_lock(self):
        client = ibk.IBKClient()

        def inspect(*args, **kwargs):
            with self.assertRaises(RunAlreadyActive):
                client.resume_auth()
            return dict(RECOGNIZED)

        self.probe.side_effect = inspect
        self.assertEqual(client.diagnose_keypad(), RECOGNIZED)
        client.resume_auth()  # The lock must also be released on success.

    def test_probe_exception_propagates_and_releases_lock(self):
        client = ibk.IBKClient()
        error = ConfigurationError("합성 진단 설정 오류")
        self.probe.side_effect = error
        with self.assertRaises(ConfigurationError) as raised:
            client.diagnose_keypad()
        self.assertIs(raised.exception, error)
        self.assertFalse(client.auth_paused)
        self.probe.side_effect = None
        self.assertEqual(client.diagnose_keypad(), RECOGNIZED)

    def test_diagnosis_preserves_authentication_pause_on_success_and_failure(self):
        for probe_error in (None, BrowserInteractionError("합성 판독 실패")):
            with self.subTest(probe_error=type(probe_error).__name__):
                client = ibk.IBKClient()
                with patch.object(crawler, "collect_snapshot", side_effect=AuthenticationError("합성 인증 실패")):
                    with self.assertRaises(AuthenticationError):
                        client.get_snapshot("00000000000001", "000101", "0007", days=1)
                self.assertTrue(client.auth_paused)
                self.probe.side_effect = probe_error
                if probe_error is None:
                    self.assertEqual(client.diagnose_keypad(), RECOGNIZED)
                else:
                    with self.assertRaises(BrowserInteractionError) as raised:
                        client.diagnose_keypad()
                    self.assertIs(raised.exception, probe_error)
                self.assertTrue(client.auth_paused)
                with patch.object(crawler, "collect_snapshot") as collect:
                    with self.assertRaises(AuthenticationPaused):
                        client.get_snapshot("00000000000001", "000101", "0007", days=1)
                    collect.assert_not_called()

    def test_ibk_import_and_client_construction_keep_probe_lazy(self):
        script = """
import importlib.abc
import sys
class NoProbeImport(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'simple_bank_korea.ibk.keypad_probe':
            raise AssertionError('Eager keypad probe import')
sys.meta_path.insert(0, NoProbeImport())
from simple_bank_korea.ibk import IBKClient, diagnose_keypad
assert callable(diagnose_keypad)
IBKClient()
"""
        result = subprocess.run(
            [sys.executable, "-c", script], cwd=Path(__file__).resolve().parent.parent,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class KeypadProbeCLITests(unittest.TestCase):
    def run_cli(self, args):
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = cli.main(args)
        return exit_code, json.loads(output.getvalue())

    def test_default_diagnose_keypad_uses_gui_and_no_saved_image(self):
        with patch.object(cli, "diagnose_keypad", return_value=dict(RECOGNIZED)) as diagnose, \
                patch.object(cli, "prepare_profile") as prepare:
            exit_code, result = self.run_cli(["diagnose-keypad"])
        self.assertEqual(exit_code, 0)
        self.assertEqual(result, RECOGNIZED)
        diagnose.assert_called_once_with(
            headless=False, profile_dir=None, timeout=45, chrome_binary=None,
            driver_path=None, field="password", observe_seconds=15, image_path=None,
        )
        prepare.assert_not_called()

    def test_cli_forwards_explicit_options(self):
        with patch.object(cli, "diagnose_keypad", return_value=dict(RECOGNIZED)) as diagnose:
            exit_code, result = self.run_cli([
                "diagnose-keypad", "--profile-dir", "synthetic-profile", "--field", "birthday",
                "--save-image", "synthetic-keypad.png", "--headless", "--timeout", "20",
                "--observe-seconds", "2.5", "--chrome-binary", "/synthetic/chrome",
                "--driver-path", "/synthetic/chromedriver",
            ])
        self.assertEqual(exit_code, 0)
        self.assertEqual(result, RECOGNIZED)
        diagnose.assert_called_once_with(
            headless=True, profile_dir="synthetic-profile", timeout=20,
            chrome_binary="/synthetic/chrome", driver_path="/synthetic/chromedriver",
            field="birthday", observe_seconds=2.5, image_path="synthetic-keypad.png",
        )

    def test_failed_diagnostics_are_printed_with_nonzero_exit(self):
        for status in ("browser_interaction_failed", "browser_permission_required", "bank_notice", "form_visible"):
            diagnostic = {"status": status, "credentials_submitted": False, "message": "합성 진단"}
            with self.subTest(status=status), \
                    patch.object(cli, "diagnose_keypad", return_value=diagnostic):
                exit_code, result = self.run_cli(["diagnose-keypad"])
            self.assertEqual(exit_code, 20)
            self.assertEqual(result, diagnostic)

    def test_ibk_errors_keep_structured_diagnostics_and_specific_exit_code(self):
        errors = (
            ConfigurationError("합성 설정 오류"),
            RunAlreadyActive("합성 동시 실행"),
            BrowserInteractionError(
                "합성 판독 실패", stage="keypad.capture", submission_attempted=False,
                keypad_diagnostic={"reason": "unsupported_image_size", "image_size": [100, 100], "image_format": "PNG"},
            ),
        )
        for error in errors:
            with self.subTest(error=error.code), patch.object(cli, "diagnose_keypad", side_effect=error):
                exit_code, result = self.run_cli(["diagnose-keypad"])
            self.assertEqual(exit_code, error.exit_code)
            self.assertEqual(result, error.diagnostic())

    def test_keyboard_interrupt_exits_130(self):
        with patch.object(cli, "diagnose_keypad", side_effect=KeyboardInterrupt), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["diagnose-keypad"]), 130)
        self.assertEqual(output.getvalue(), "")

    def test_cli_rejects_credentials_and_unsupported_field_before_probe(self):
        invalid = (
            ["--bank-num", "synthetic"], ["--account", "synthetic"],
            ["--password", "synthetic"], ["--birthday", "synthetic"], ["--field", "account"],
        )
        with patch.object(cli, "diagnose_keypad") as diagnose:
            for args in invalid:
                with self.subTest(args=args), redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit) as raised:
                    cli.main(["diagnose-keypad", *args])
                self.assertEqual(raised.exception.code, 2)
        diagnose.assert_not_called()

    def test_prepare_profile_preserves_its_existing_arguments_and_exit_behavior(self):
        diagnostic = {"status": "bank_notice", "manual_step_completed": True}
        with patch.object(cli, "prepare_profile", return_value=diagnostic) as prepare, \
                patch.object(cli, "diagnose_keypad") as diagnose:
            exit_code, result = self.run_cli([
                "prepare-profile", "--profile-dir", "synthetic-profile",
                "--chrome-binary", "/synthetic/chrome", "--driver-path", "/synthetic/chromedriver",
                "--timeout", "30", "--observe-seconds", "3", "--include-alert-text",
            ])
        self.assertEqual(exit_code, 0)
        self.assertEqual(result, diagnostic)
        prepare.assert_called_once_with(
            "synthetic-profile", timeout=30, chrome_binary="/synthetic/chrome",
            driver_path="/synthetic/chromedriver", observe_seconds=3, include_alert_text=True,
        )
        diagnose.assert_not_called()

    def test_prepare_profile_still_requires_profile_and_rejects_headless(self):
        with patch.object(cli, "prepare_profile") as prepare:
            for args in ([], ["--profile-dir", "synthetic-profile", "--headless"]):
                with self.subTest(args=args), redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit) as raised:
                    cli.main(["prepare-profile", *args])
                self.assertEqual(raised.exception.code, 2)
        prepare.assert_not_called()


if __name__ == "__main__":
    unittest.main()
