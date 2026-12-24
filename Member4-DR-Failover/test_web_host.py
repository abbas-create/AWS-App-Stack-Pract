"""No IMDS requests, privileged writes, timers or service operations."""

import subprocess
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import web_host as host


class HostTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("web_host.os.geteuid", return_value=0, create=True))
        stack.enter_context(patch("builtins.print"))
        self.answer = stack.enter_context(patch("builtins.input", return_value="STOP-1A"))
        self.where = stack.enter_context(patch("web_host.identity", return_value=("primary", host.PRIMARY)))
        self.cmd = stack.enter_context(patch("web_host.subprocess.run"))
        self.file = stack.enter_context(patch("web_host.HEADER"))
        self.file.read_text.return_value = 'Header always set X-Serving-AZ "us-east-1a"\n'

    def test_wrong_instance_dr_host_and_cancellation(self):
        with self.assertRaises(RuntimeError):
            host.control("fault", "other")
        self.where.return_value = ("standby", host.DR)
        with self.assertRaises(RuntimeError):
            host.control("fault", "standby")
        self.cmd.assert_not_called()
        self.where.return_value = ("primary", host.PRIMARY)
        self.answer.return_value = ""
        with self.assertRaises(RuntimeError):
            host.control("fault", "primary")
        self.assertNotIn("stop", str(self.cmd.call_args_list))

    def test_timer_must_be_active_before_stop(self):
        self.cmd.side_effect = [None, None, None, subprocess.CalledProcessError(1, "is-active")]
        with self.assertRaises(subprocess.CalledProcessError):
            host.control("fault", "primary")
        self.assertNotIn("stop", str(self.cmd.call_args_list))
        self.assertIn("--on-active=5min", str(self.cmd.call_args_list))

    def test_stop_and_early_recovery_order(self):
        host.control("fault", "primary")
        host.control("recover", "primary")
        calls = [list(call.args[0]) for call in self.cmd.call_args_list]
        self.assertIn("--on-active=5min", calls[2])
        self.assertEqual(calls[3][-1], host.UNIT + ".timer")
        self.assertEqual(calls[4][1:], ["stop", "httpd"])
        self.assertEqual(calls[5][1:], ["start", "httpd"])
        self.assertEqual(calls[6][1:], ["is-active", "--quiet", "httpd"])
        self.assertEqual(calls[7][1:], ["stop", host.UNIT + ".timer"])

    def test_modified_label_is_preserved(self):
        self.file.is_symlink.return_value = False
        self.file.read_text.return_value = "someone else's configuration"
        with self.assertRaises(RuntimeError):
            host.control("unlabel", "primary")
        self.file.unlink.assert_not_called()
        self.cmd.assert_not_called()


if __name__ == "__main__":
    unittest.main()
