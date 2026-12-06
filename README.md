# HAMNET–HOIP Bridge

Experimental Python SIP/RTP gateway and bidirectional bridge between HAMNET and Hams Over IP (HOIP), with WireProxy, SOCKS5 UDP, DTMF authentication and local QSO review/export.

## Architecture

```text
HOIP SIP <--> PJSUA2 bridge <--> loopback SIP gateway <--> WireProxy <--> HAMNET PBX
                     RTP <--> local RTP/RTCP pairs <--> SOCKS5 UDP
```

Python 3.12+; gateway and QSO commands use only the standard library. The bridge requires native `pjsua2` bindings compatible with your Python/platform (the original targeted Windows x64/Python 3.12 with pjsua2-python). Install those separately; no native binaries are bundled. Install WireProxy separately and provide a private working WireGuard/WireProxy configuration. The package does not create a VPN configuration or fetch binaries.

## Installation

```sh
python -m pip install .
hamnet-hoip --help
```

Copy `examples/config.example.toml` to `config.toml`. Replace documentation-only addresses and set `media_network` to the authorized HAMNET network (the original used `44.128.0.0/10`). Configure WireProxy's SOCKS listener on loopback port 1080 and its SIP UDP tunnel on loopback port 15060, forwarding to your PBX. Set `wireproxy_config` to your own private file. The gateway owns the WireProxy process and stops it on exit.

Start two terminals:

```sh
hamnet-hoip --config config.toml gateway
hamnet-hoip --config config.toml bridge
```

The bridge prompts for SIP users, passwords and PIN if not present in the environment. `HAMNET_SIP_HOST` defaults to the configured PBX; `HOIP_SIP_HOST` must be supplied. Optional `*_SIP_AUTH` defaults to the corresponding user. See `.env.example` for environment variable names (not loaded automatically). Avoid storing passwords in shell history. Use `PIN#destination#` after answering; HOIP destinations require six digits, HAMNET destinations 8–32 digits, as in the original. The PIN must be 6–16 digits with no default.

## QSO logging

Local JSON records are created only after an established SIP dialog (INVITE/2xx/ACK) ends. They are pending until reviewed. No audio is recorded. Optional `qso/callsign-map.csv` with columns `Peer,Callsign` maps SIP extensions to callsigns. Review after stopping the gateway; do not run concurrent review/export processes.

```sh
hamnet-hoip qso-list
hamnet-hoip qso-review <id> --confirm --callsign <callsign>
hamnet-hoip qso-review <id> --discard
hamnet-hoip qso-export
```

Confirmed records export to `HAMNET-QSO.csv` and `HAMNET-QSO.adi`. Digital voice over Internet is recorded, without invented RF frequency or band. This is not an RF award-credit log. Existing PowerShell QSO JSON records are not automatically migrated.

## Security and limitations

- Loopback only; one fixed SIP client endpoint. The original LAN option is intentionally removed. SIP and RTP are unencrypted at the application layer; the WireGuard tunnel protects only its own leg. Trusted networks only. No full SIP proxy, IPv6, ICE, SRTP, RTCP mux, active non-audio media or multiple audio streams. Symmetric RTP required. The original notes a WireProxy 1.1.3 UDP listener issue; verify your installed version and interoperability.
- DTMF PIN is an access check, not strong identity authentication. Limit access at the PBX/firewall; the bridge is not intended for public/untrusted callers. One active bridged call at a time.
- Remote SDP is rewritten only for tracked dialogs; destinations are restricted to the configured IPv4 network. Unsupported SDP is dropped rather than sent directly. SOCKS associations depend on the local WireProxy relay behavior.
- Native SIP message logging is disabled. Local QSO files contain peer identifiers; protect them and do not commit them. Optional `--log-file` rotates Python diagnostics. WireProxy output is suppressed; troubleshoot it separately.
- The original Windows QSO popup is replaced by explicit CLI review. Persistent worker supervisor is replaced by direct process management, without automatic restart. No live SIP/PJSUA2/WireProxy interoperability test has been performed.
- No license is asserted; choose a license after confirming rights to publish the original code.

## Development

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```
