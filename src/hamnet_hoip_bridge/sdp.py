"""Rewrite supported remote SDP to a local RTP/RTCP pair."""
from ipaddress import IPv4Address
import re


def audio_only_sdp(body):
    """Keep media indexes for offer/answer, declining non-audio with port zero."""
    lines = body.splitlines()
    output = []
    rejected = False
    for line in lines:
        if line.startswith('m='):
            fields = line.split()
            if len(fields) < 4:
                raise ValueError('Invalid SDP media description')
            rejected = fields[0] != 'm=audio'
            if rejected:
                fields[1] = '0'
                line = ' '.join(fields)
        # A bundle-only section can use port zero without being rejected.
        if rejected and line.strip() == 'a=bundle-only':
            continue
        output.append(line)
    if output == lines:
        return body
    return '\r\n'.join(output) + '\r\n'


def rewrite_sdp(body, allocate):
    body = audio_only_sdp(body)
    lines = body.splitlines()
    media = [i for i, line in enumerate(lines) if line.startswith('m=')]
    audio = [i for i in media if lines[i].split()[0] == 'm=audio']
    if not audio:
        return body
    if len(audio) != 1:
        raise ValueError('Multiple audio streams unsupported')
    start = audio[0]
    end = next((i for i in media if i > start), len(lines))
    parts = lines[start].split()
    port = int(parts[1])
    if not port:
        return body
    session, section, tail = lines[:media[0]], lines[start:end], lines[end:]
    unsupported = ('a=candidate:', 'a=ice-', 'a=rtcp-mux', 'a=crypto:', 'a=fingerprint:')
    if parts[2] != 'RTP/AVP' or any(line.startswith(unsupported) for line in session + section):
        raise ValueError('Only plain IPv4 RTP without ICE or RTCP mux supported')
    connection = next((line for line in section if line.startswith('c=')), None) or next((line for line in session if line.startswith('c=')), '')
    match = re.fullmatch(r'c=IN IP4\s+([0-9.]+)\s*', connection)
    if not match:
        raise ValueError('Missing IPv4 media address')
    ip = str(IPv4Address(match[1]))
    if ip == '0.0.0.0':
        return body
    rtcp = next((line for line in section if line.startswith('a=rtcp:')), None)
    rtcp_ip, rtcp_port = ip, port + 1
    if rtcp:
        match = re.fullmatch(r'a=rtcp:(\d+)(?:\s+IN IP4\s+([0-9.]+))?\s*', rtcp)
        if not match:
            raise ValueError('Invalid RTCP attribute')
        rtcp_port, rtcp_ip = int(match[1]), match[2] or ip
    local = allocate((ip, port), (rtcp_ip, rtcp_port))
    parts[1] = str(local)
    section[0] = ' '.join(parts)
    section = [line for line in section if not line.startswith(('c=', 'a=rtcp:'))]
    section.insert(1, 'c=IN IP4 127.0.0.1')
    section.append(f'a=rtcp:{local+1} IN IP4 127.0.0.1')
    return '\r\n'.join(lines[:start] + section + tail) + '\r\n'
