# HAMNET–HOIP Bridge

![HAMNET–HOIP Bridge banner](assets/banner.png)

A Python SIP/RTP gateway and bidirectional voice bridge between HAMNET and Hams Over IP (HOIP), with WireProxy integration, SOCKS5 UDP tunneling, SDP rewriting and DTMF dialing.

## Live deployment

**Status: Live and operational in both directions.**

### HAMNET → HOIP

1. Dial `237370235232`.
2. When you hear the dial tone, enter the desired HOIP extension followed by `#`.
3. Try the HOIP news channel: `90002#`.

### HOIP → HAMNET

1. Dial `400761`.
2. When you hear the dial tone, enter the desired HAMNET extension followed by `#`.
3. Try the echo test service: `23720032539210#`.

## Features

- Bidirectional SIP calling with PJSUA2.
- Continuous 425 Hz dial tone that stops when dialing begins.
- DTMF destination selection with `#` as the terminator.
- WireProxy process management and SOCKS5 UDP transport.
- SIP routing, dialog tracking and SDP rewriting for RTP/RTCP.
- Runtime SIP credentials and configurable local ports.

## Architecture

```text
HOIP SIP/RTP <--> PJSUA2 bridge <--> Python gateway <--> WireProxy <--> HAMNET PBX
                                    SIP + RTP/RTCP     WireGuard
```

The gateway runs on loopback and forwards HAMNET signaling through a WireProxy UDP tunnel. Media is relayed through SOCKS5 UDP associations. HOIP uses a separate SIP transport.

## Requirements

- Python 3.12 or later.
- Native `pjsua2` Python bindings compatible with the host platform and Python version.
- WireProxy executable and a working private WireProxy configuration.
- SIP accounts and network access for HAMNET and HOIP.

Install PJSUA2 and WireProxy separately. The package does not bundle native binaries or VPN credentials.

## Installation

```sh
python -m pip install .
hamnet-hoip --help
```

Copy `examples/config.example.toml` to `config.toml` and set the PBX address, port, authorized media network and WireProxy configuration path. Configure WireProxy with a loopback SOCKS5 listener on port 1080 and a UDP tunnel on loopback port 15060 forwarding to the HAMNET PBX. Use matching ports in `config.toml`.

## Configuration

| Variable | Purpose |
| --- | --- |
| `HAMNET_SIP_HOST` | HAMNET SIP server; defaults to the configured PBX |
| `HAMNET_SIP_USER` | HAMNET SIP user |
| `HAMNET_SIP_AUTH` | Optional authentication username |
| `HAMNET_SIP_PASSWORD` | HAMNET SIP password |
| `HOIP_SIP_HOST` | HOIP SIP server |
| `HOIP_SIP_USER` | HOIP SIP user |
| `HOIP_SIP_AUTH` | Optional authentication username |
| `HOIP_SIP_PASSWORD` | HOIP SIP password |

The CLI prompts for required values when environment variables are unset. Password prompts are hidden. Authentication usernames default to the corresponding SIP user. `.env.example` lists supported variables; it is not loaded automatically. Keep private configuration files and credentials outside version control.

## Running

Start the gateway in one terminal:

```sh
hamnet-hoip --config config.toml gateway
```

Start the bridge in a second terminal:

```sh
hamnet-hoip --config config.toml bridge
```

After answering, the bridge plays a 425 Hz dial tone. Enter the destination followed by `#` within 45 seconds. HOIP destinations accept 5–6 digits; HAMNET destinations accept 8–32 digits. One bridged call can be active at a time.

## Deployment considerations

Restrict inbound callers and outbound destinations using SIP provider, PBX and firewall policies. Keep WireProxy listeners on loopback. SIP and RTP use UDP; WireGuard protects the tunneled leg. The gateway supports IPv4, a single audio stream, separate RTP/RTCP ports and symmetric RTP. ICE, SRTP and RTCP multiplexing are not supported.

Native SIP message logging is disabled. Optional gateway diagnostics can be written to a rotating local file using `--log-file` before the command name. WireProxy runs as a managed subprocess and stops when the gateway exits.

## Development

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```

The unit tests cover configuration, SIP dialog handling, SDP rewriting, SOCKS5 framing, gateway routing, dialing and audio tone generation. End-to-end testing requires the native SIP bindings, WireProxy and access to both networks.
