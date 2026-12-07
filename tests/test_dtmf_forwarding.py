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
        self.manager = self.module.Bridge("hamnet.test", "hoip.test")
        self.bridge = self.module.CallSession(self.manager, "HAMNET")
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
            session=self.bridge, account_name=name, finished=False,
            stop_prompt=Mock(), isActive=Mock(return_value=True), dialDtmf=Mock(),
            getAudioMedia=Mock(),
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

    def test_non_media_stages_do_not_relay(self):
        for stage in ("idle", "answering", "number", "dial", "end"):
            with self.subTest(stage=stage):
                self.bridge.stage = stage
                self.receive(self.outgoing, "1")
                if stage != "number":
                    self.receive(self.incoming, "1")
        self.incoming.dialDtmf.assert_not_called()
        self.outgoing.dialDtmf.assert_not_called()

    def test_meshphone_second_stage_after_confirmation(self):
        self.bridge.stage = "number"
        self.bridge.target = "HOIP"
        for digit in "91030478#":
            self.receive(self.incoming, digit)
        self.assertEqual((self.bridge.stage, self.bridge.buffer), ("dial", "91030478"))
        self.outgoing.dialDtmf.assert_not_called()
        # Simulate the bridge's transition after dialing and confirmation.
        self.bridge.buffer = ""
        self.bridge.stage = "talk"
        for digit in "9995000":
            self.receive(self.incoming, digit)
        self.assertEqual(self.outgoing.dialDtmf.call_args_list,
                         [call(digit) for digit in "9995000"])
        self.assertEqual(self.bridge.buffer, "")

    def test_early_media_relays_in_both_directions(self):
        self.bridge.stage = "ringing"
        for digit in "9995000#":
            self.receive(self.incoming, digit)
        self.receive(self.outgoing, "*")
        self.assertEqual(self.outgoing.dialDtmf.call_args_list,
                         [call(digit) for digit in "9995000#"])
        self.incoming.dialDtmf.assert_called_once_with("*")
        self.assertEqual(self.bridge.stage, "ringing")
        self.assertEqual(self.bridge.buffer, "")
        self.incoming.getAudioMedia.assert_called_with(-1)
        self.outgoing.getAudioMedia.assert_called_with(-1)

    def test_early_media_requires_audio_on_both_legs(self):
        self.bridge.stage = "ringing"
        for leg in (self.incoming, self.outgoing):
            with self.subTest(leg=leg.account_name):
                leg.getAudioMedia.side_effect = FakePjError()
                self.receive(self.incoming, "1")
                self.receive(self.outgoing, "2")
                leg.getAudioMedia.side_effect = None
        self.incoming.dialDtmf.assert_not_called()
        self.outgoing.dialDtmf.assert_not_called()
        self.assertEqual(self.bridge.stage, "ringing")
        self.receive(self.incoming, "3")
        self.outgoing.dialDtmf.assert_called_once_with("3")

    def test_early_media_send_failure_does_not_end_call(self):
        self.bridge.stage = "ringing"
        self.outgoing.dialDtmf.side_effect = FakePjError()
        self.receive(self.incoming, "1")
        self.assertEqual(self.bridge.stage, "ringing")
        self.assertIn("failed", self.logs.call_args.args[0])

    def test_unrelated_leg_is_ignored(self):
        self.receive(self.make_leg("HAMNET"), "1")
        self.incoming.dialDtmf.assert_not_called()
        self.outgoing.dialDtmf.assert_not_called()

    def test_concurrent_reverse_session_does_not_receive_other_digits(self):
        other = self.module.CallSession(self.manager, "HOIP")
        other.stage = "talk"
        other.incoming = self.make_leg("HOIP")
        other.outgoing = self.make_leg("HAMNET")
        other.incoming.session = other.outgoing.session = other
        self.receive(self.incoming, "1")
        self.receive(other.incoming, "2")
        self.receive(self.outgoing, "3")
        self.receive(other.outgoing, "4")
        self.outgoing.dialDtmf.assert_called_once_with("1")
        other.outgoing.dialDtmf.assert_called_once_with("2")
        self.incoming.dialDtmf.assert_called_once_with("3")
        other.incoming.dialDtmf.assert_called_once_with("4")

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
