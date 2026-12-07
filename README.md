# HAMNET-HOIP Bridge

![HAMNET-HOIP Bridge banner](assets/banner.png)

A Python SIP/RTP gateway and bidirectional voice bridge between HAMNET and Hams Over IP (HOIP), with WireProxy integration, SOCKS5 UDP tunneling, SDP rewriting and DTMF dialing.

## Live deployment

**Status: Live and operational in both directions.**

See official [announcement](https://radioamador.online/f/hamnet-e-hams-over-ip-j%C3%A1-permitem-chamadas-nos-dois-sentidos) (in Portuguese).

### HAMNET → HOIP

1. Dial `238122`.
2. When you hear the dial tone, enter the desired HOIP extension followed by `#`.
3. Try the HOIP News service: `90002#`.

### HOIP → HAMNET

1. Dial `400761`.
2. When you hear the dial tone, enter the desired HAMNET extension followed by `#`.
3. Try the HAMNET News service: `237200325392#`.

The operational bridge is hosted at a site designed for communications resilience, with:

- **Primary Internet:** Starlink low Earth orbit (LEO) satellite connectivity.
- **Backup Internet:** LTE cellular connectivity.
- **Uninterruptible power supply (UPS):** short-term power continuity during outages and generator startup.
- **Power generator:** backup electricity for extended grid failures.

The combination of independent Internet access technologies and layered backup power provides a high degree of resilience, including during major infrastructure disruptions and catastrophic events. Continued operation still depends on equipment, fuel, network availability and the condition of both remote telephone systems. The bridge is a supplementary amateur-radio communications resource, not a guaranteed emergency telephone service.

## Why this bridge matters

[HAMNET](https://hamnet.eu/site/) (High-speed Amateur Radio Multimedia NETwork) provides an IP backbone operated by radio amateurs, including RF-based infrastructure and regional SIP telephone systems. [Hams Over IP (HOIP)](https://hamsoverip.com/) provides a worldwide amateur-radio telephone network with voice services and connections to other VoIP systems.

Both networks are already interconnected with other amateur-radio networks. For example, HAMNET has links to the AREDN ecosystem, including MeshPhone telephony where configured, while HOIP peers with several international VoIP networks. These existing interconnections already provide useful shared services and indirect communication paths, but a direct calling link between HAMNET and HOIP was missing. **This project was developed specifically to fill that gap**, enabling radio amateurs on either network to call extensions on the other without relying on an intermediary network or a shared conference room.

**To the best of our knowledge, this is the first dedicated bridge allowing direct, bidirectional extension dialing between HAMNET and HOIP.** It brings the two telephone systems together without requiring callers to maintain a separate SIP account on the destination network. Radio amateurs can use their existing SIP phones and softphones to reach colleagues on the other system.

### Amateur-radio telephony ecosystem

```mermaid
flowchart LR
    H["HAMNET<br/>RF backbone telephony"]
    B["HAMNET-HOIP<br/>Bridge"]
    O["HOIP<br/>Hams Over IP"]
    M["MeshPhone<br/>AREDN mesh telephony"]
    H <--> B <--> O
    H <--> M
    M <--> O
    O <--> A["AmateurWire"]
    O <--> G["Global World VoIP"]
    O <--> C["Hams Over IP Canada"]
    O <--> N["HamVoIP NL"]
    O <--> R["HMASN / AREDN"]
    O <--> Z["NZSIP"]
    classDef bridge fill:#0d746b,stroke:#10b9ae,color:#fff,stroke-width:3px
    class B bridge
```

*Conceptual overview of the interconnected networks. The arrows represent bidirectional calling relationships, not automatic transit routing through the bridge. Regional interconnections and available routes depend on the participating systems.*

### Services and opportunities

| Service | What it enables |
| --- | --- |
| Direct extension calling | Voice calls between HAMNET and HOIP radio amateurs using their existing telephones. |
| Conference bridges | Participation in amateur-radio club meetings, technical discussions and voice nets hosted on HOIP. |
| Audio feeds | Listening to amateur-radio news, bulletins and other hosted audio services. |
| Echo tests | Testing voice connectivity and the bidirectional audio path. |
| RF-linked services | Access to supported HOIP radio gateways, including AllStar-linked services, subject to operator permissions and technical compatibility. |
| Interconnected VoIP networks | Opportunities for broader international communication through existing peer networks, such as MeshPhone, AmateurWire and NZSIP, where the necessary dialing and routing are supported. |
| Emergency communications | Additional voice communication paths for amateur-radio operators coordinating during infrastructure disruptions. |

Calls to individual services depend on the destination network's policies, numbering plan and availability. This bridge accepts 2–32 digit HOIP destinations and 8–32 digit HAMNET destinations, including leading zeros. The complete number is passed unchanged to the destination SIP provider. Existing peer-network links may require additional DTMF dialing or specific account permissions; not every route in the diagram has been verified through this implementation.

For current network and service directories, see the [HOIP reference lists](https://hamsoverip.github.io/wiki/reference/), [HOIP service overview](https://hamsoverip.github.io/wiki/about/) and [HAMNET network overview](https://uska.ch/en/radio-amateurs/operation/digital-networks/hamnet/).

### Alternative communication paths through MeshPhone

Existing interconnections can also bring HAMNET and HOIP users together without using the dedicated HAMNET-HOIP bridge. MeshPhone is a practical example of how different amateur-radio telephone networks can share services and provide alternative communication paths.

From HOIP Premium, users can access the MeshPhone gateway as follows:

1. Dial `91030478`.
2. Wait for the second dial tone.
3. Enter the desired seven-digit MeshPhone number using DTMF. For example, dial `9732193` to join a MeshPhone conference room.

To test this route through the bridge from HAMNET, dial `238122`, enter `91030478#` at the bridge dial tone, then wait for the MeshPhone dial tone and enter the seven-digit destination (for example, `9732193`). The initial `#` submits the gateway number to HOIP; subsequent digits are forwarded to the remote call rather than collected as a new bridge destination. This route has been reported working on HOIP Premium; availability through the bridge depends on the bridge account's routing permissions and must be verified with live calls. Other linked-network destinations, including `910304` followed by a supported three-digit gateway code, can likewise be attempted without prefix rewriting. See the [linked-network directory](https://hamsoverip.github.io/wiki/reference/linked/) for network-specific dialing instructions.

HAMNET users can join the same conference by dialing `9732193` directly through their existing MeshPhone integration. MeshPhone and HAMNET can already call each other directly, including without a conventional telephone extension where direct addressing is supported.

However, this existing HOIP-to-MeshPhone gateway accepts seven-digit MeshPhone destinations and does not accommodate the longer HAMNET telephone numbers. Although both communities can meet in a shared MeshPhone conference, this indirect route does not provide general direct extension-to-extension calling between HOIP and HAMNET.

This limitation illustrates why the HAMNET-HOIP bridge was developed: shared conferences already offered a way for both communities to communicate, but direct extension-to-extension calling was the missing component.

### Building a more resilient interconnected network

Every additional independently operated HAMNET-HOIP bridge strengthens the interconnection between the two systems. Deploying bridges in different regions, with different power sources and Internet providers, can reduce reliance on any single site and provide alternate calling paths when a bridge or its local infrastructure becomes unavailable.

In this scenario, any ham radio operator with direct access to the HAMNET backbone (via RF or other method) will instanly have access to all the existing HOIP resources.

## Deploy your own bridge

Licensed radio amateurs, clubs and network operators are encouraged to deploy their own independent HAMNET-HOIP bridge. Clone this repository and operate a node using your own extensions, infrastructure and network access. Each additional bridge helps make the two networks more interconnected and resilient.

### What you need

- A valid amateur-radio licence and callsign, together with authorization to use the participating networks.
- A HAMNET VoIP extension and its SIP credentials, with connectivity to the relevant HAMNET PBX.
- A Hams Over IP extension and its SIP credentials. See [Hams Over IP](https://hamsoverip.com/) for account and registration information.
- A dedicated, always-on bare-metal computer (a small PC, mini-PC or server) capable of running Python, the native PJSUA2 bindings and WireProxy.
- Reliable access to both networks, including a working WireProxy configuration for the HAMNET side of this deployment.
- Appropriate PBX permissions, caller and destination restrictions, and compliance with local amateur-radio regulations and the policies of both networks.

For higher availability, consider a UPS, a generator, redundant Internet uplinks (such as LEO or GEO satellite technology) and a location geographically separated from other bridge sites.

### Get started

Clone this repository using its Git URL and enter the project directory:

```sh
git clone <repository-url>
cd hamnet-hoip-bridge
```

Follow the requirements, installation, configuration and running instructions below. Test calling and two-way audio in both directions using your own extensions before advertising the bridge to other radio amateurs. Publish your bridge access numbers and operating information so that users can choose an alternative bridge when needed.

## Features

- Bidirectional SIP calling with PJSUA2.
- Continuous 425 Hz dial tone that stops when dialing begins.
- DTMF destination selection with `#` as the terminator.
- WireProxy process management and SOCKS5 UDP transport.
- SIP routing, dialog tracking and SDP rewriting for RTP/RTCP.
- Runtime SIP credentials and configurable local ports.

## Architecture

The PJSUA2 bridge connects the HOIP SIP/RTP transport to the Python gateway, which communicates with the HAMNET PBX through WireProxy over WireGuard. The gateway runs on loopback and forwards HAMNET signaling through a WireProxy UDP tunnel. Media is relayed through SOCKS5 UDP associations. HOIP uses a separate SIP transport.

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

After answering, the bridge plays a 425 Hz dial tone. Enter the destination followed by `#` within 45 seconds. HOIP destinations accept 2–32 digits; HAMNET destinations accept 8–32 digits. After the initial destination is submitted, DTMF is relayed in both directions during confirmed calls and during ringing when both legs have available audio (early media). Wait for the remote dial tone or prompt before entering further digits. The existing 60-second outbound setup timeout still applies until the outgoing call is confirmed. Multiple independent bridged calls can be active simultaneously, including calls initiated from both networks. Each session has its own dialing buffer, timers, SIP legs and audio connections.

## Concurrent calls

Set `max_sessions` in `[gateway]` to the desired shared conversation limit (default 2, range 1–16). Set `max_media_allocations` to at least four times that limit (default 16, maximum 128). Restart both processes after changing these values. The native PJSIP build must support at least `2 * max_sessions + 2` SIP calls and enough conference ports; both PBXs must permit simultaneous calls on the registered accounts. Capacity above the default requires deployment-specific verification. Calls above the session limit are rejected with SIP 486 when the native stack has capacity to accept the INVITE. The gateway still uses one local SIP client, not one client per conversation.

## Deployment considerations

Restrict inbound callers and outbound destinations using SIP provider, PBX and firewall policies. Keep WireProxy listeners on loopback. SIP and RTP use UDP; WireGuard protects the tunneled leg. The gateway supports IPv4, a single audio stream, separate RTP/RTCP ports and symmetric RTP. In a mixed audio/video SDP, the gateway keeps the supported audio stream and declines non-audio streams with port zero in both directions. ICE, SRTP and RTCP multiplexing are not supported for audio.

Native SIP message logging is disabled. Optional gateway diagnostics can be written to a rotating local file using `--log-file` before the command name. WireProxy runs as a managed subprocess and stops when the gateway exits.

## Development

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```

The unit tests cover configuration, SIP dialog handling, SDP rewriting, SOCKS5 framing, gateway routing, dialing, DTMF forwarding (including early media) and audio tone generation. End-to-end testing requires the native SIP bindings, WireProxy and access to both networks.

## Maintainer and contact

The HAMNET-HOIP Bridge and its Python package are developed and maintained by **Luís Pinto (CR7CKE)**.

| Contact | Details |
| --- | --- |
| Name | Luís Pinto |
| Callsign | CR7CKE |
| DMR ID | `2680920` |
| Personal HAMNET VoIP extension | `237370235232` | 
| Personal HOIP extension | `400753` |

For technical questions, feedback, interoperability testing or assistance with deploying an independent bridge, contact the maintainer via HOIP or open an issue in this repository.

## Acknowledgement and Thanks

I would like to thank [CT7AFY](https://www.qrz.com/db/CT7AFY) for all the testing and collaboration during the implementation of this bridge. 73.
