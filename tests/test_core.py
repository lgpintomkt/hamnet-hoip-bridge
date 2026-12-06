import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch, Mock
from hamnet_hoip_bridge.config import GatewayConfig, SipCredentials, bridge_pin
from hamnet_hoip_bridge.sip import Message, Dialog, Event, peer_identity
from hamnet_hoip_bridge.sdp import rewrite_sdp
from hamnet_hoip_bridge.wireproxy import udp_header
from hamnet_hoip_bridge.qso import QsoStore
from hamnet_hoip_bridge.gateway import Gateway


def event(method='INVITE', code=0, remote=False, seq=1, tags=('a','')):
    return Event('test', seq, method, code, remote, *tags)


class CoreTests(unittest.TestCase):
    def test_credentials_hidden(self):
        c = SipCredentials('example.invalid','test','test','dummy-secret')
        self.assertNotIn('dummy-secret', repr(c))
        with patch.dict('os.environ', {'BRIDGE_PIN':'invalid'}):
            with self.assertRaises(ValueError):
                bridge_pin()

    def test_config(self):
        with self.assertRaises(ValueError):
            GatewayConfig('192.0.2.10')
        with self.assertRaises(ValueError):
            GatewayConfig('192.0.2.10', media_network='192.0.2.0/24', client_port=15061)

    def test_sip_framing(self):
        m = Message.parse(b'INVITE sip:x@127.0.0.1:15061 SIP/2.0\r\ni: test\r\nCSeq: 1 INVITE\r\nf: <sip:test:dummy-secret@example.invalid>;tag=a\r\nt: <sip:x@example.invalid>\r\nRoute: <sip:127.0.0.1:15061;lr>\r\nl: 1\r\n\r\nabc')
        self.assertEqual(m.event(False), event())
        self.assertEqual(peer_identity(m, True), 'test')
        m.rewrite_route(False,'192.0.2.10',5060,15061)
        wire = m.encode()
        self.assertIn(b'INVITE sip:x@192.0.2.10:5060',wire)
        self.assertNotIn(b'Route:',wire)
        self.assertIn(b'Content-Length: 3\r\n\r\nabc',wire)

    def test_dialog(self):
        d = Dialog(event())
        d.observe(event(code=401,remote=True,tags=('a','b')))
        self.assertEqual(d.state,'challenged')
        d = Dialog(event())
        d.observe(event(code=200,remote=True,tags=('a','b')))
        d.observe(event('ACK',tags=('a','b')))
        self.assertEqual(d.state,'established')
        d.observe(event('BYE',remote=True,seq=2,tags=('wrong','a')))
        self.assertEqual(d.state,'established')
        d.observe(event('BYE',remote=True,seq=2,tags=('b','a')))
        self.assertEqual(d.state,'closed')
        self.assertFalse(d.permits_sdp(event(code=200,remote=True,tags=('a','b'))))

    def test_cancel_race(self):
        d = Dialog(event())
        d.observe(event('CANCEL'))
        d.observe(event(code=200,remote=True,tags=('a','b')))
        d.observe(event('ACK',tags=('a','b')))
        self.assertEqual(d.state,'established')

    def test_sdp(self):
        sdp = 'v=0\r\nc=IN IP4 192.0.2.10\r\nm=audio 4000 RTP/AVP 0\r\na=rtcp:4002 IN IP4 192.0.2.11\r\n'
        def allocate(a,b):
            self.assertEqual(a,('192.0.2.10',4000)); self.assertEqual(b,('192.0.2.11',4002)); return 20000
        result = rewrite_sdp(sdp, allocate)
        self.assertIn('m=audio 20000 RTP/AVP 0',result)
        self.assertIn('a=rtcp:20001 IN IP4 127.0.0.1',result)
        with self.assertRaises(ValueError):
            rewrite_sdp(sdp+'a=ice-ufrag:test\r\n',allocate)
        with self.assertRaises(ValueError):
            rewrite_sdp(sdp+'m=video 5000 RTP/AVP 99\r\n',allocate)

    def test_socks_header(self):
        self.assertEqual(udp_header(('192.0.2.10',4000)),bytes.fromhex('00000001c000020a0fa0'))

    def test_qso_export(self):
        with tempfile.TemporaryDirectory() as root:
            store = QsoStore(root)
            d = Dialog(event(),peer='TEST1ABC',state='established',answered=datetime.now(timezone.utc))
            store.record(d,'Local BYE')
            store.export()
            self.assertNotIn('<EOR>', (Path(root)/'HAMNET-QSO.adi').read_text())
            store.review(store.records()[0]['QsoId'],True,notes='=formula')
            adi = (Path(root)/'HAMNET-QSO.adi').read_text()
            self.assertIn('<MODE:12>DIGITALVOICE',adi)
            self.assertIn('<PROP_MODE:8>INTERNET',adi)
            self.assertNotIn('<BAND:',adi)
            self.assertIn("'=formula", (Path(root)/'HAMNET-QSO.csv').read_text())

    def test_media_allowlist(self):
        cfg = GatewayConfig('192.0.2.10',media_network='192.0.2.0/24',qso_enabled=False)
        gateway = Gateway(cfg,None)
        with self.assertRaises(ValueError):
            gateway.allocate('test',('198.51.100.1',4000),('192.0.2.10',4001))

    def test_gateway_lifecycle(self):
        cfg = GatewayConfig('192.0.2.10',media_network='192.0.2.0/24',qso_enabled=False)
        sock = Mock()
        g = Gateway(cfg,sock)
        client, upstream = ('127.0.0.1',cfg.client_port), ('127.0.0.1',cfg.tunnel_port)
        def packet(first, method, seq=1, tags=('a','')):
            h = [first, 'Call-ID: test', f'CSeq: {seq} {method}',
                 f'From: <sip:TEST1ABC@example.invalid>;tag={tags[0]}',
                 'To: <sip:TEST2ABC@example.invalid>' + (f';tag={tags[1]}' if tags[1] else '')]
            return ('\r\n'.join(h)+'\r\n\r\n').encode()
        invite = packet('INVITE sip:TEST2ABC@example.invalid SIP/2.0','INVITE')
        g.forward(invite,('127.0.0.1',9999))
        sock.sendto.assert_not_called()
        g.forward(invite,client)
        self.assertEqual(sock.sendto.call_args.args[1],upstream)
        g.forward(packet('SIP/2.0 200 OK','INVITE',tags=('a','b')),upstream)
        self.assertEqual(sock.sendto.call_args.args[1],client)
        g.forward(packet('ACK sip:x@example.invalid SIP/2.0','ACK',tags=('a','b')),client)
        self.assertEqual(g.dialogs['test'].state,'established')
        g.forward(packet('BYE sip:x@example.invalid SIP/2.0','BYE',2,('b','a')),upstream)
        self.assertEqual(g.dialogs['test'].state,'closed')
        g.close()
