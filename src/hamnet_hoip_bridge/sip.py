"""Minimal SIP framing and dialog state; deliberately not a full SIP stack."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
import time


@dataclass
class Message:
    head: str
    body: str

    @classmethod
    def parse(cls, data):
        head, sep, body = data.decode('latin-1').partition('\r\n\r\n')
        if not sep or not head:
            raise ValueError('Invalid SIP framing')
        return cls(head, body)

    @property
    def first(self):
        return self.head.split('\r\n', 1)[0]

    def header(self, names):
        head = re.sub(r'\r\n[ \t]+', ' ', self.head)
        match = re.search(rf'(?im)^(?:{names}):[ \t]*([^\r\n]*)', head)
        return match[1].strip() if match else ''

    def encode(self):
        head = re.sub(r'(?im)^(?:Content-Length|l):[^\r\n]*(?:\r\n|$)', '', self.head)
        return (head.rstrip('\r\n') + f'\r\nContent-Length: {len(self.body.encode("latin-1"))}\r\n\r\n' + self.body).encode('latin-1')

    def event(self, remote):
        seq = re.fullmatch(r'(\d{1,10})\s+([A-Z]+)', self.header('CSeq'))
        call_id = self.header('Call-ID|i')
        if not seq or not call_id or len(call_id) > 512:
            return None
        response = re.match(r'^SIP/2\.0 (\d{3})(?:\s|$)', self.first)
        if not response and not re.fullmatch(rf'{seq[2]} \S+ SIP/2\.0', self.first):
            return None
        def tag(value):
            match = re.search(r'(?:^|;)\s*tag=([^;\s,]+)', value.rsplit('>', 1)[-1], re.I)
            return match[1] if match else ''
        return Event(call_id, int(seq[1]), seq[2], int(response[1]) if response else 0,
                     remote, tag(self.header('From|f')), tag(self.header('To|t')))

    def rewrite_route(self, remote, pbx, pbx_port, local_port):
        if remote:
            if re.fullmatch(r'\d+\s+(INVITE|UPDATE)', self.header('CSeq')):
                pattern = rf'(?im)^((?:Contact|m):[^\r\n]*?sip:(?:[^@<>\s]+@)?){re.escape(pbx)}(?::{pbx_port})?(?=[;>\s]|$)'
                self.head = re.sub(pattern, lambda m: m[1]+f'127.0.0.1:{local_port}', self.head)
        else:
            pattern = rf'^([A-Z]+\s+sip:(?:[^@\s]+@)?)127\.0\.0\.1:{local_port}(?=[;\s])'
            self.head = re.sub(pattern, lambda m: m[1]+f'{pbx}:{pbx_port}', self.head)
            self.head = re.sub(rf'(?im)^Route:[ \t]*<sip:127\.0\.0\.1:{local_port}(?:;[^>\r\n]*)?>[ \t]*(?:\r\n|$)', '', self.head)


@dataclass(frozen=True)
class Event:
    id: str
    seq: int
    method: str
    code: int
    remote: bool
    from_tag: str
    to_tag: str


@dataclass
class Dialog:
    initial: Event
    peer: str = ''
    state: str = 'inviting'
    to_tag: str = ''
    touched: float = field(default_factory=time.monotonic)
    answered: datetime | None = None

    def tags_match(self, e):
        same = (e.remote == self.initial.remote) != bool(e.code)
        tags = (self.initial.from_tag, self.to_tag)
        return bool(self.to_tag) and (e.from_tag, e.to_tag) == (tags if same else tags[::-1])

    def permits_sdp(self, e):
        i = self.initial
        if self.state == 'inviting':
            return e.method == 'INVITE' and e.seq == i.seq and e.from_tag == i.from_tag and ((e.code != 0 and e.remote != i.remote) or (not e.code and e.remote == i.remote and not e.to_tag))
        return self.state in ('answered', 'established') and self.tags_match(e)

    def observe(self, e):
        i = self.initial
        if self.state == 'inviting' and e.code and self.permits_sdp(e):
            if 200 <= e.code < 300 and e.to_tag:
                self.state, self.to_tag = 'answered', e.to_tag
                self.answered = datetime.now(timezone.utc)
            elif e.code in (401, 407):
                self.state = 'challenged'
            elif e.code >= 300:
                self.state = 'closed'
        elif self.state == 'answered' and not e.code and e.method == 'ACK' and e.seq == i.seq and e.remote == i.remote and self.tags_match(e):
            self.state = 'established'
        elif self.state in ('answered', 'established') and not e.code and e.method == 'BYE' and self.tags_match(e):
            self.state = 'closed'
        self.touched = time.monotonic()


def peer_identity(message, remote):
    value = message.header('From|f' if remote else 'To|t')
    angle = re.search(r'<([^>]+)>', value)
    value = angle[1] if angle else value
    match = re.search(r'(?i)\b(?:sips?|tel):([^@;?<>\s]+)', value)
    # Never retain URI passwords, hostnames or arbitrary display text.
    return match[1].split(':', 1)[0][:128] if match else ''
