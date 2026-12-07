import unittest
from unittest.mock import Mock, patch
from hamnet_hoip_bridge.config import GatewayConfig, SipCredentials
from hamnet_hoip_bridge.sip import Message, Dialog, Event
from hamnet_hoip_bridge.sdp import audio_only_sdp, rewrite_sdp
from hamnet_hoip_bridge.wireproxy import udp_header
from hamnet_hoip_bridge.gateway import Gateway


def event(method='INVITE', code=0, remote=False, seq=1, tags=('a','')):
    return Event('test', seq, method, code, remote, *tags)


class CoreTests(unittest.TestCase):
    def test_credentials_hidden(self):
        c = SipCredentials('example.invalid','test','test','dummy-secret')
        self.assertNotIn('dummy-secret', repr(c))

    def test_config(self):
        with self.assertRaises(ValueError):
            GatewayConfig('192.0.2.10')
        with self.assertRaises(ValueError):
            GatewayConfig('192.0.2.10', media_network='192.0.2.0/24', client_port=15061)

    def test_sip_framing(self):
        m = Message.parse(b'INVITE sip:x@127.0.0.1:15061 SIP/2.0\r\ni: test\r\nCSeq: 1 INVITE\r\nf: <sip:test:dummy-secret@example.invalid>;tag=a\r\nt: <sip:x@example.invalid>\r\nRoute: <sip:127.0.0.1:15061;lr>\r\nl: 1\r\n\r\nabc')
        self.assertEqual(m.event(False), event())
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

    def test_audio_and_video(self):
        session = 'v=0\r\nc=IN IP4 192.0.2.10\r\n'
        audio = 'm=audio 4000 RTP/AVP 0 101\r\na=rtpmap:101 telephone-event/8000\r\n'
        video = 'm=video 5000 RTP/AVP 99\r\nc=IN IP4 192.0.2.20\r\na=rtcp-mux\r\n'
        for sections in (audio + video, video + audio):
            with self.subTest(sections=sections):
                allocate = Mock(return_value=20000)
                output = rewrite_sdp(session + sections, allocate)
                allocate.assert_called_once_with(('192.0.2.10', 4000), ('192.0.2.10', 4001))
                self.assertIn('m=audio 20000 RTP/AVP 0 101\r\nc=IN IP4 127.0.0.1', output)
                self.assertIn('a=rtcp:20001 IN IP4 127.0.0.1', output)
                self.assertIn('a=rtpmap:101 telephone-event/8000', output)
                self.assertIn('m=video 0 RTP/AVP 99', output)
                self.assertEqual(output.index('m=audio') < output.index('m=video'), sections.startswith(audio))

    def test_inactive_audio_and_other_media(self):
        allocate = Mock()
        for audio in ('', 'm=audio 0 RTP/AVP 0\r\n'):
            body = audio + 'm=application 9000 UDP/DTLS/SCTP webrtc-datachannel\r\n'
            self.assertIn('m=application 0 ', rewrite_sdp(body, allocate))
        allocate.assert_not_called()
        local = 'm=audio 4000 RTP/AVP 0\r\nm=video 0 RTP/AVP 99\r\na=bundle-only\r\n'
        self.assertEqual(audio_only_sdp(local), local.replace('a=bundle-only\r\n', ''))

    def test_gateway_mixed_sdp_both_directions(self):
        cfg = GatewayConfig('192.0.2.10', media_network='192.0.2.0/24')
        gateway = Gateway(cfg, Mock())
        gateway.allocate = Mock(return_value=20000)
        client = ('127.0.0.1', cfg.client_port)
        headers = ('\r\nCall-ID: mixed\r\nCSeq: 1 INVITE\r\nFrom: <sip:a@example.invalid>;tag=a'
                   '\r\nTo: <sip:b@example.invalid>')
        body = 'v=0\r\nc=IN IP4 192.0.2.10\r\nm=audio 4000 RTP/AVP 0\r\nm=video 5000 RTP/AVP 99\r\n'
        payload = '\r\nContent-Type: application/sdp\r\n\r\n' + body
        for first, source, tag, port in [
            ('INVITE sip:b@example.invalid SIP/2.0', client, '', 4000),
            ('SIP/2.0 200 OK', gateway.upstream, ';tag=b', 20000),
        ]:
            gateway.forward((first + headers + tag + payload).encode(), source)
            wire, destination = gateway.sip.sendto.call_args.args
            self.assertEqual(destination, gateway.upstream if source == client else client)
            message = Message.parse(wire)
            self.assertIn(f'm=audio {port} ', message.body)
            self.assertIn('m=video 0 ', message.body)
            self.assertEqual(int(message.header('Content-Length')), len(message.body.encode()))
        gateway.allocate.assert_called_once_with('mixed', ('192.0.2.10', 4000), ('192.0.2.10', 4001))

    def test_socks_header(self):
        self.assertEqual(udp_header(('192.0.2.10',4000)),bytes.fromhex('00000001c000020a0fa0'))

    def test_media_allowlist(self):
        cfg = GatewayConfig('192.0.2.10',media_network='192.0.2.0/24')
        gateway = Gateway(cfg,None)
        with self.assertRaises(ValueError):
            gateway.allocate('test',('198.51.100.1',4000),('192.0.2.10',4001))

    def test_gateway_lifecycle(self):
        cfg = GatewayConfig('192.0.2.10',media_network='192.0.2.0/24')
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

    def test_media_capacity_and_independent_release(self):
        cfg = GatewayConfig('192.0.2.10', media_network='192.0.2.0/24',
                            max_sessions=2, max_media_allocations=8)
        gateway = Gateway(cfg, Mock())
        def sock(port):
            return Mock(getsockname=Mock(return_value=('127.0.0.1', port)))
        def channel(local, target, socks_port):
            return Mock(local=local)
        with patch('hamnet_hoip_bridge.gateway.udp_socket', side_effect=sock), \
             patch('hamnet_hoip_bridge.gateway.MediaChannel', side_effect=channel):
            for i in range(8):
                gateway.allocate(str(i), ('192.0.2.10', 4000), ('192.0.2.10', 4001))
            with self.assertRaises(ValueError):
                gateway.allocate('overflow', ('192.0.2.10', 4000), ('192.0.2.10', 4001))
            pairs = list(gateway.media.values())
            gateway.release('0')
            for c in pairs[0]:
                c.close.assert_called_once()
            for pair in pairs[1:]:
                for c in pair:
                    c.close.assert_not_called()
            gateway.allocate('replacement', ('192.0.2.10', 4000), ('192.0.2.10', 4001))
            self.assertEqual(len(gateway.media), 8)
