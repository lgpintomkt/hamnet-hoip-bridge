"""Managed WireProxy process and local SOCKS5 UDP associations."""
from contextlib import contextmanager
from ipaddress import IPv4Address
from pathlib import Path
import socket
import struct
import subprocess
import time


def udp_socket(port=0):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(('127.0.0.1', port))
        s.setblocking(False)
        return s
    except BaseException:
        s.close()
        raise


def read_exact(sock, size):
    result = bytearray()
    while len(result) < size:
        data = sock.recv(size - len(result))
        if not data:
            raise ConnectionError('SOCKS connection closed')
        result.extend(data)
    return bytes(result)


def udp_header(address):
    host, port = address
    return b'\0\0\0\x01' + IPv4Address(host).packed + struct.pack('!H', port)


class Association:
    def __init__(self, port):
        self.tcp = socket.create_connection(('127.0.0.1', port), timeout=3)
        self.udp = None
        try:
            self.tcp.sendall(b'\x05\x01\x00')
            if read_exact(self.tcp, 2) != b'\x05\x00':
                raise ConnectionError('SOCKS authentication unsupported')
            self.tcp.sendall(b'\x05\x03\x00\x01' + b'\0'*6)
            version, status, reserved, atyp = read_exact(self.tcp, 4)
            if (version, status, reserved) != (5, 0, 0):
                raise ConnectionError('SOCKS UDP ASSOCIATE refused')
            size = {1: 4, 4: 16}.get(atyp)
            if atyp == 3:
                size = read_exact(self.tcp, 1)[0]
            if size is None:
                raise ConnectionError('Invalid SOCKS address type')
            read_exact(self.tcp, size)
            relay = struct.unpack('!H', read_exact(self.tcp, 2))[0]
            if not relay:
                raise ConnectionError('Invalid SOCKS relay port')
            self.udp = udp_socket()
            # WireProxy may advertise a misleading address; the relay is local.
            self.udp.connect(('127.0.0.1', relay))
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.udp is not None:
            self.udp.close()
        self.tcp.close()


def reachable(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=.25):
            return True
    except OSError:
        return False


@contextmanager
def managed_wireproxy(cfg):
    if reachable(cfg.socks_port):
        raise RuntimeError('SOCKS port already in use')
    if not cfg.wireproxy_config or not Path(cfg.wireproxy_config).is_file():
        raise ValueError('Provide an existing private WireProxy configuration')
    proc = subprocess.Popen([cfg.wireproxy_executable, '-c', str(Path(cfg.wireproxy_config).resolve())],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + cfg.startup_timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError('WireProxy exited during startup')
            if reachable(cfg.socks_port) and proc.poll() is None:
                break
            time.sleep(.25)
        else:
            raise RuntimeError('WireProxy startup timeout')
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
