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
        self.modules = patch.dict(sys.modules, {'pjsua2': native})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.bridge_module = importlib.import_module('hamnet_hoip_bridge.bridge')
        self.addCleanup(sys.modules.pop, 'hamnet_hoip_bridge.bridge', None)

    def dial(self, target, number):
        bridge = self.bridge_module.Bridge('hamnet.example.invalid', 'hoip.example.invalid')
        bridge.stage = 'number'
        bridge.target = target
        for digit in number + '#':
            bridge.digit(digit)
        return bridge

    def test_hoip_destinations(self):
        for number in ('90002', '123456'):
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
            leg.assert_called_once_with(bridge.accounts['HOIP'])
            leg.return_value.makeCall.assert_called_once_with('sip:90002@hoip.example.invalid', options.return_value)
        self.assertEqual(bridge.stage, 'ringing')
        bridge.incoming.hangup.assert_not_called()

    def test_hamnet_destination(self):
        bridge = self.dial('HAMNET', '23720032539210')
        self.assertEqual((bridge.stage, bridge.buffer), ('dial', '23720032539210'))

    def test_invalid_destinations(self):
        for target, number in [('HOIP', ''), ('HOIP', '1234'), ('HOIP', '1234567'), ('HAMNET', '1234567'), ('HAMNET', '1'*33), ('HOIP', '1234*')]:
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
