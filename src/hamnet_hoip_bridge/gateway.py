"""Loopback-only single-client SIP/RTP gateway."""
from contextlib import ExitStack
from ipaddress import IPv4Address, IPv4Network
import logging
import time
import socket
from .wireproxy import Association, udp_socket, udp_header, managed_wireproxy
from .sip import Message, Dialog
from .sdp import audio_only_sdp, rewrite_sdp

log = logging.getLogger(__name__)


class MediaChannel:
    def __init__(self, local, target, socks_port):
        self.local, self.target = local, target
        self.prefix = udp_header(target)
        self.association = Association(socks_port)
        self.client = None

    def close(self):
        self.local.close()
        self.association.close()

    def pump(self):
        for _ in range(64):
            try:
                data, peer = self.local.recvfrom(65535)
            except BlockingIOError:
                break
            if peer[0] != '127.0.0.1':
                continue
            if self.client is None:
                self.client = peer
            if self.client == peer:
                self.association.udp.send(self.prefix + data)
        for _ in range(64):
            try:
                data = self.association.udp.recv(65535)
            except BlockingIOError:
                break
            if self.client and len(data) > 10 and data.startswith(self.prefix):
                self.local.sendto(data[10:], self.client)


class Gateway:
    def __init__(self, cfg, sip):
        self.cfg, self.sip = cfg, sip
        self.upstream = ('127.0.0.1', cfg.tunnel_port)
        self.client = None
        self.dialogs = {}
        self.media = {}
        self.network = IPv4Network(cfg.media_network)

    def release(self, call_id):
        for key in list(self.media):
            if key[0] == call_id:
                for channel in self.media.pop(key):
                    channel.close()

    def allocate(self, call_id, rtp, rtcp):
        for host, port in (rtp, rtcp):
            if IPv4Address(host) not in self.network or not 1 <= port <= 65535:
                raise ValueError('Media outside allowed network or port range')
        key = (call_id, rtp, rtcp)
        if key in self.media:
            return self.media[key][0].local.getsockname()[1]
        if len(self.media) >= self.cfg.max_media_allocations:
            raise ValueError('Media capacity reached')
        for port in range(20000, 30000, 2):
            with ExitStack() as stack:
                try:
                    a = udp_socket(port); stack.callback(a.close)
                    b = udp_socket(port+1); stack.callback(b.close)
                except OSError:
                    continue
                first = MediaChannel(a, rtp, self.cfg.socks_port); stack.callback(first.close)
                second = MediaChannel(b, rtcp, self.cfg.socks_port); stack.callback(second.close)
                self.media[key] = (first, second)
                stack.pop_all()
                return port
        raise ValueError('No local RTP pair available')

    def forward(self, data, source):
        remote = source == self.upstream
        if remote and self.client is None:
            return
        if not remote and source != ('127.0.0.1', self.cfg.client_port):
            return
        message = Message.parse(data)
        if not remote:
            self.client = source
        event = message.event(remote)
        dialog = self.dialogs.get(event.id) if event else None
        if event and not event.code and event.method == 'INVITE' and event.from_tag and not event.to_tag:
            if dialog is None:
                if len(self.dialogs) >= 128:
                    # Retire inactive tombstones before refusing new dialogs.
                    retired = sorted((d.touched, k) for k, d in self.dialogs.items() if d.state == 'closed')
                    if not retired:
                        return
                    del self.dialogs[retired[0][1]]
                dialog = self.dialogs[event.id] = Dialog(event)
            elif dialog.state == 'challenged' and event.remote == dialog.initial.remote and event.from_tag == dialog.initial.from_tag and event.seq > dialog.initial.seq:
                dialog.initial, dialog.state = event, 'inviting'
        # Reject unsupported remote body types rather than bypass the media tunnel.
        kind = message.header('Content-Type|c').split(';',1)[0].strip().lower()
        if remote and message.body:
            if kind == 'application/sdp':
                if not dialog or not dialog.permits_sdp(event):
                    return
                message.body = rewrite_sdp(message.body, lambda a,b: self.allocate(event.id,a,b))
            elif kind.startswith('multipart/'):
                return
        elif message.body and kind == 'application/sdp':
            message.body = audio_only_sdp(message.body)
        message.rewrite_route(remote, self.cfg.pbx_address, self.cfg.pbx_port, self.cfg.sip_port)
        self.sip.sendto(message.encode(), self.client if remote else self.upstream)
        if dialog and event:
            before = dialog.state
            dialog.observe(event)
            if dialog.state in ('closed','challenged') and before != dialog.state:
                self.release(event.id)

    def tick(self):
        for _ in range(64):
            try:
                data, source = self.sip.recvfrom(65535)
            except BlockingIOError:
                break
            try:
                self.forward(data, source)
            except (ValueError, IndexError, ConnectionError, OSError):
                log.warning('SIP datagram dropped (invalid or unavailable routing/media)')
        for pair in list(self.media.values()):
            for channel in pair:
                try:
                    channel.pump()
                except (ConnectionResetError, ConnectionRefusedError, BlockingIOError):
                    pass
        now = time.monotonic()
        for key, dialog in list(self.dialogs.items()):
            if dialog.state == 'closed' and now-dialog.touched > 300:
                del self.dialogs[key]
            elif dialog.state in ('inviting','challenged') and now-dialog.touched > 900:
                self.release(key)
                dialog.state, dialog.touched = 'closed', now

    def close(self):
        for key in list(self.dialogs):
            self.release(key)
        self.dialogs.clear()
        self.sip.close()


def run_gateway(cfg):
    with managed_wireproxy(cfg) as process:
        gateway = Gateway(cfg, udp_socket(cfg.sip_port))
        try:
            log.info('Gateway ready on loopback')
            while process.poll() is None:
                gateway.tick()
                time.sleep(.005)
            raise RuntimeError('WireProxy stopped unexpectedly')
        finally:
            gateway.close()
