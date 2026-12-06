"""Non-secret settings and runtime credentials."""
from dataclasses import dataclass, field
from getpass import getpass
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import os
import re
import tomllib


@dataclass(frozen=True)
class GatewayConfig:
    pbx_address: str
    pbx_port: int = 5060
    sip_port: int = 15061
    tunnel_port: int = 15060
    socks_port: int = 1080
    client_port: int = 15062
    media_network: str = "44.128.0.0/10"
    wireproxy_executable: str = "wireproxy"
    wireproxy_config: str = ""
    startup_timeout: float = 20
    qso_directory: str = "qso"
    internet_access: str = ""
    qso_enabled: bool = True

    def __post_init__(self):
        ip = IPv4Address(self.pbx_address)
        network = IPv4Network(self.media_network)
        if ip not in network:
            raise ValueError("PBX must belong to the configured HAMNET network")
        ports = (self.pbx_port, self.sip_port, self.tunnel_port, self.socks_port, self.client_port)
        if any(type(p) is not int or not 1 <= p <= 65535 for p in ports):
            raise ValueError("Invalid port")
        if len(set(ports[1:])) != 4:
            raise ValueError("Local ports must be distinct")
        if not 0 < self.startup_timeout <= 300:
            raise ValueError("Invalid startup timeout")


@dataclass(frozen=True, repr=False)
class SipCredentials:
    host: str
    user: str
    auth: str
    password: str = field(repr=False)

    def __post_init__(self):
        if not re.fullmatch(r"[A-Za-z0-9.-]+(?::[0-9]{1,5})?", self.host):
            raise ValueError("Invalid SIP host")
        if ':' in self.host and not 1 <= int(self.host.rsplit(':', 1)[1]) <= 65535:
            raise ValueError("Invalid SIP server port")
        if not re.fullmatch(r"[A-Za-z0-9_.+-]+", self.user):
            raise ValueError("Invalid SIP user")
        if not self.auth or not self.password:
            raise ValueError("Missing SIP authentication")

    def as_tuple(self):
        return self.host, self.user, self.auth, self.password


def load_gateway(path):
    with Path(path).open("rb") as file:
        return GatewayConfig(**tomllib.load(file)["gateway"])


def credentials(name, default_host=""):
    prefix = f"{name}_SIP_"
    host = os.getenv(prefix + "HOST") or default_host or input(f"{name} SIP host: ").strip()
    user = os.getenv(prefix + "USER") or input(f"{name} SIP user: ").strip()
    auth = os.getenv(prefix + "AUTH") or user
    password = os.getenv(prefix + "PASSWORD") or getpass(f"{name} SIP password: ")
    return SipCredentials(host, user, auth, password)


def bridge_pin():
    pin = os.getenv("BRIDGE_PIN") or getpass("Bridge PIN (6–16 digits): ")
    if not re.fullmatch(r"[0-9]{6,16}", pin):
        raise ValueError("PIN must contain 6–16 ASCII digits; no default PIN")
    return pin
