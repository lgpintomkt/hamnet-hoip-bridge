import importlib
import sys
import tempfile
import types
import unittest
import wave
from unittest.mock import Mock, patch

from hamnet_hoip_bridge.prompts import write_prompts


class DialingTests(unittest.TestCase):
    def setUp(self):
        native = types.ModuleType('pjsua2')
        native.Call = type('Call', (), {})
        native.Account = type('Account', (), {})
        native.PJSUA_INVALID_ID = -1
        native.Error = type('Error', (Exception,), {})
        self.modules = patch.dict(sys.modules, {'pjsua2': native})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.bridge_module = importlib.import_module('hamnet_hoip_bridge.bridge')
        self.addCleanup(sys.modules.pop, 'hamnet_hoip_bridge.bridge', None)

    def dial(self, target, number):
        manager = self.bridge_module.Bridge('hamnet.example.invalid', 'hoip.example.invalid')
        bridge = self.bridge_module.CallSession(manager, 'HAMNET' if target == 'HOIP' else 'HOIP')
        bridge.stage = 'number'
        for digit in number + '#':
            bridge.digit(digit)
        return bridge

    def test_hoip_destinations(self):
        for number in ('78', '3192', '3194', '90002', '123456', '91030478',
                       '910304818', '0316001', '0' * 32):
            with self.subTest(number=number):
                bridge = self.dial('HOIP', number)
                self.assertEqual((bridge.stage, bridge.buffer), ('dial', number))

    def test_news_number_starts_hoip_call(self):
        bridge = self.dial('HOIP', '90002')
        bridge.incoming = Mock(finished=False, player=None)
        bridge.accounts['HOIP'] = object()
        pj = self.bridge_module.pj
        pj.PJSIP_INV_STATE_CONFIRMED = 5
        with patch.object(self.bridge_module, 'Leg') as leg, patch.object(self.bridge_module, 'options') as options:
            bridge.tick()
            leg.assert_called_once_with(bridge.accounts['HOIP'], session=bridge)
            leg.return_value.makeCall.assert_called_once_with('sip:90002@hoip.example.invalid', options.return_value)
        self.assertEqual(bridge.stage, 'ringing')
        bridge.incoming.hangup.assert_not_called()

    def test_extended_numbers_are_sent_unchanged(self):
        for number in ('78', '3192', '91030478', '910304818', '0316001', '0' * 32):
            with self.subTest(number=number):
                bridge = self.dial('HOIP', number)
                bridge.incoming = Mock(finished=False, player=None)
                bridge.accounts['HOIP'] = object()
                self.bridge_module.pj.PJSIP_INV_STATE_CONFIRMED = 5
                with patch.object(self.bridge_module, 'Leg') as leg, patch.object(self.bridge_module, 'options') as options:
                    bridge.tick()
                    leg.return_value.makeCall.assert_called_once_with(
                        f'sip:{number}@hoip.example.invalid', options.return_value)
                self.assertEqual(bridge.stage, 'ringing')
                bridge.incoming.hangup.assert_not_called()

    def test_hamnet_length_boundaries(self):
        for number in ('0' * 8, '1' * 32):
            with self.subTest(number=number):
                bridge = self.dial('HAMNET', number)
                self.assertEqual((bridge.stage, bridge.buffer), ('dial', number))

    def test_rejection_does_not_log_destination(self):
        for number in ('1234*', '9876543210' * 3 + '987'):
            with self.subTest(number=number), patch('builtins.print') as log:
                self.assertEqual(self.dial('HOIP', number).stage, 'end')
                log.assert_called_once()
                self.assertNotIn(number.rstrip('*'), log.call_args.args[0])

    def test_hamnet_destination(self):
        bridge = self.dial('HAMNET', '23720032539210')
        self.assertEqual((bridge.stage, bridge.buffer), ('dial', '23720032539210'))

    def test_invalid_destinations(self):
        for target, number in [('HOIP', ''), ('HOIP', '1'), ('HOIP', '1'*33), ('HAMNET', '1234567'), ('HAMNET', '1'*33), ('HOIP', '1234*')]:
            with self.subTest(target=target, number=number):
                self.assertEqual(self.dial(target, number).stage, 'end')

    def test_dial_tone(self):
        with tempfile.TemporaryDirectory() as path:
            with wave.open(write_prompts(path)['number'], 'rb') as wav:
                self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()), (1, 2, 8000))
                self.assertEqual(wav.getnframes(), 47*8000)
                wav.setpos(8000)
                import struct
                samples = struct.unpack('<8000h', wav.readframes(8000))
                crossings = sum(a <= 0 < b for a, b in zip(samples, samples[1:]))
                self.assertTrue(424 <= crossings <= 426)

    def test_interleaved_dialing_both_directions(self):
        module = self.bridge_module
        manager = module.Bridge('hamnet.example.invalid', 'hoip.example.invalid', 3)
        sources = ('HAMNET', 'HAMNET', 'HOIP')
        numbers = ('90002', '3192', '237200325392')
        for source in sources:
            session = module.CallSession(manager, source)
            session.stage = 'number'
            manager.sessions.append(session)
        for index in range(max(map(len, numbers)) + 1):
            for session, number in zip(manager.sessions, numbers):
                if index < len(number) + 1:
                    session.digit((number + '#')[index])
        self.assertEqual([s.buffer for s in manager.sessions], list(numbers))
        self.assertEqual([s.target for s in manager.sessions], ['HOIP', 'HOIP', 'HAMNET'])
        self.assertTrue(all(s.stage == 'dial' for s in manager.sessions))

    def test_media_and_hangup_are_session_local(self):
        module = self.bridge_module
        manager = module.Bridge('h', 'o', 2)
        for source in ('HAMNET', 'HOIP'):
            session = module.CallSession(manager, source)
            session.stage = 'talk'
            session.incoming = Mock(finished=False, player=None)
            session.outgoing = Mock(finished=False, player=None)
            manager.sessions.append(session)
            session.update_media()
            a = session.incoming.getAudioMedia.return_value
            b = session.outgoing.getAudioMedia.return_value
            a.startTransmit.assert_called_once_with(b)
            b.startTransmit.assert_called_once_with(a)
        first, second = manager.sessions
        first.incoming.finished = True
        first.outgoing.isActive.return_value = False
        manager.tick()
        self.assertEqual(manager.sessions, [second])
        self.assertEqual(second.stage, 'talk')
        second.incoming.hangup.assert_not_called()
        second.outgoing.hangup.assert_not_called()

    def test_dashboard_tracks_one_record_per_session(self):
        from hamnet_hoip_bridge.config import DashboardConfig
        from hamnet_hoip_bridge.dashboard import CallLog

        calls = CallLog(DashboardConfig(mode="private", show_destination=True), 2)
        module = self.bridge_module
        manager = module.Bridge("h", "o", calls=calls)
        manager.accounts["HOIP"] = object()
        session = module.CallSession(manager, "HAMNET")
        manager.sessions.append(session)
        session.incoming = Mock(finished=False, player=None)
        session.stage = "number"
        for digit in "90002":
            session.digit(digit)
        self.assertEqual(calls.snapshot()["active"][0]["destination"], "")
        session.digit("#")
        module.pj.PJSIP_INV_STATE_CONFIRMED = 5
        with patch.object(module, "Leg") as leg, patch.object(module, "options"):
            outgoing = leg.return_value
            outgoing.finished = False
            outgoing.getInfo.return_value.state = 3
            manager.tick()
            row = calls.snapshot()["active"][0]
            self.assertEqual((row["status"], row["destination"]), ("Calling", "90002"))
            outgoing.getInfo.return_value.state = 5
            manager.tick()
            self.assertEqual(calls.snapshot()["active"][0]["status"], "Connected")
            outgoing.finished = True
            manager.tick()
            session.incoming.finished = True
            manager.tick()
            self.assertEqual(calls.snapshot()["active"], [])
            self.assertEqual([r["status"] for r in calls.snapshot()["history"]], ["Completed"])
