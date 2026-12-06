"""Exercise the DTMF callback without native SIP bindings or network access."""
import importlib.util
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch


class FakePjError(Exception):
    status = 12345


class DtmfForwardingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fake_pj = ModuleType("pjsua2")
        fake_pj.Call = object
        fake_pj.Account = object
        fake_pj.PJSUA_INVALID_ID = -1
        fake_pj.Error = FakePjError
        # Load a private copy so other tests retain their own PJSUA2 setup.
        source = importlib.util.find_spec("hamnet_hoip_bridge.bridge")
        spec = importlib.util.spec_from_file_location(
            "hamnet_hoip_bridge._dtmf_test_bridge", source.origin
        )
        cls.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"pjsua2": fake_pj}):
            spec.loader.exec_module(cls.module)

    def setUp(self):
        self.bridge = self.module.Bridge("hamnet.test", "hoip.test")
        self.bridge.stage = "talk"
        self.bridge.incoming = self.make_leg("HAMNET")
        self.bridge.outgoing = self.make_leg("HOIP")
        self.incoming = self.bridge.incoming
        self.outgoing = self.bridge.outgoing
        logs = patch("builtins.print")
        self.logs = logs.start()
        self.addCleanup(logs.stop)

    def make_leg(self, name):
        return SimpleNamespace(
            bridge=self.bridge, account_name=name, finished=False,
            stop_prompt=Mock(), isActive=Mock(return_value=True), dialDtmf=Mock(),
        )

    def receive(self, leg, digit):
        self.module.Leg.onDtmfDigit(leg, SimpleNamespace(digit=digit))

    def test_initial_destination_is_collected_not_forwarded(self):
        self.bridge.stage = "number"
        self.bridge.target = "HOIP"
        for digit in "90002#":
            self.receive(self.incoming, digit)
        self.assertEqual(self.bridge.buffer, "90002")
        self.assertEqual(self.bridge.stage, "dial")
        self.assertEqual(self.incoming.stop_prompt.call_count, 6)
        self.outgoing.dialDtmf.assert_not_called()

    def test_forward_digits_in_both_directions_in_order(self):
        digits = "0123456789*#11"
        for digit in digits:
            self.receive(self.incoming, digit)
            self.receive(self.outgoing, digit)
        expected = [call(digit) for digit in digits]
        self.assertEqual(self.outgoing.dialDtmf.call_args_list, expected)
        self.assertEqual(self.incoming.dialDtmf.call_args_list, expected)
        self.assertEqual(self.bridge.stage, "talk")
        self.assertEqual(self.bridge.buffer, "")
        self.incoming.stop_prompt.assert_not_called()
        self.outgoing.stop_prompt.assert_not_called()

    def test_reverse_call_origin_is_supported(self):
        self.incoming.account_name = "HOIP"
        self.outgoing.account_name = "HAMNET"
        self.receive(self.incoming, "#")
        self.outgoing.dialDtmf.assert_called_once_with("#")

    def test_non_talk_stages_do_not_relay(self):
        for stage in ("idle", "answering", "number", "dial", "ringing", "end"):
            with self.subTest(stage=stage):
                self.bridge.stage = stage
                self.receive(self.outgoing, "1")
                if stage != "number":
                    self.receive(self.incoming, "1")
        self.incoming.dialDtmf.assert_not_called()
        self.outgoing.dialDtmf.assert_not_called()

    def test_unrelated_leg_is_ignored(self):
        self.receive(self.make_leg("HAMNET"), "1")
        self.incoming.dialDtmf.assert_not_called()
        self.outgoing.dialDtmf.assert_not_called()

    def test_missing_peer_is_ignored(self):
        self.bridge.outgoing = None
        self.receive(self.incoming, "1")
        self.outgoing.dialDtmf.assert_not_called()

    def test_finished_peer_is_ignored(self):
        self.outgoing.finished = True
        self.receive(self.incoming, "1")
        self.outgoing.isActive.assert_not_called()
        self.outgoing.dialDtmf.assert_not_called()

    def test_finished_source_is_ignored(self):
        self.incoming.finished = True
        self.receive(self.incoming, "1")
        self.outgoing.dialDtmf.assert_not_called()

    def test_inactive_peer_is_ignored(self):
        self.outgoing.isActive.return_value = False
        self.receive(self.incoming, "1")
        self.outgoing.dialDtmf.assert_not_called()

    def test_send_failure_does_not_end_call(self):
        self.outgoing.dialDtmf.side_effect = FakePjError()
        self.receive(self.incoming, "1")
        self.assertEqual(self.bridge.stage, "talk")
        self.assertIn("failed", self.logs.call_args.args[0])
        self.outgoing.dialDtmf.side_effect = None
        self.receive(self.incoming, "2")
        self.outgoing.dialDtmf.assert_called_with("2")

    def test_activity_check_failure_does_not_end_call(self):
        self.outgoing.isActive.side_effect = FakePjError()
        self.receive(self.incoming, "1")
        self.outgoing.dialDtmf.assert_not_called()
        self.assertEqual(self.bridge.stage, "talk")
        self.assertIn("failed", self.logs.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
