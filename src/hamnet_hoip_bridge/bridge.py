"""PJSUA2 bidirectional call bridge (native dependency)."""
from datetime import datetime, timezone
import gc
from tempfile import TemporaryDirectory
import re
import time

import pjsua2 as pj

from .prompts import write_prompts


def utc():
    return datetime.now(timezone.utc).strftime("%H:%M:%SZ")


def options(code=0):
    op = pj.CallOpParam(True)
    op.statusCode = code
    op.opt.audioCount = 1
    op.opt.videoCount = 0
    return op


def account_config(host, user, auth, password):
    cfg = pj.AccountConfig()
    cfg.callConfig.timerMinSESec = 90
    cfg.callConfig.timerSessExpiresSec = 1800
    cfg.idUri = f"sip:{user}@{host}"
    cfg.regConfig.registrarUri = f"sip:{host}"
    cfg.sipConfig.authCreds.append(
        pj.AuthCredInfo("digest", "*", auth, 0, password)
    )
    return cfg


class Leg(pj.Call):
    def __init__(self, account, call_id=pj.PJSUA_INVALID_ID, session=None):
        super().__init__(account, call_id)
        self.account_name = account.name
        self.bridge = account.bridge
        self.session = session
        self.finished = False
        self.prompt_stage = None
        self.player = None
        self.prompt_media = None
        self.prompt_retry_at = 0.0

    def stop_prompt(self):
        # Disconnect the audio source before destroying it or joining the calls.
        player, media = self.player, self.prompt_media
        self.player = None
        self.prompt_media = None
        self.prompt_stage = None
        self.prompt_retry_at = 0.0
        if player is not None and media is not None:
            try:
                player.stopTransmit(media)
            except pj.Error:
                pass  # The port may already have been removed.

    def prompt(self, stage):
        if self.prompt_stage == stage or self.finished:
            return
        if time.monotonic() < self.prompt_retry_at:
            return
        if self.player is not None:
            self.stop_prompt()
        try:
            media = self.getAudioMedia(-1)
        except pj.Error:
            return  # Retry when SIP audio becomes active.
        try:
            player = pj.AudioMediaPlayer()
            player.createPlayer(self.bridge.prompts[stage], pj.PJMEDIA_FILE_NO_LOOP)
            player.startTransmit(media)
        except pj.Error as exc:
            # Do not mark the tone as playing when the connection fails.
            self.prompt_retry_at = time.monotonic() + 1.0
            print(f"{utc()} Dial tone unavailable (PJSIP {exc.status}); retrying.")
            return
        self.player = player
        self.prompt_media = media
        self.prompt_stage = stage
        print(f"{utc()} Dial tone started (425 Hz).", flush=True)

    def onCallState(self, prm):
        info = self.getInfo()
        if info.state == pj.PJSIP_INV_STATE_DISCONNECTED:
            self.finished = True
            self.stop_prompt()
            print(f"{utc()} {self.account_name}: call ended (SIP {info.lastStatusCode}).")
        elif info.state == pj.PJSIP_INV_STATE_CONFIRMED:
            if self.session and self is self.session.incoming and self.session.stage == "answering":
                self.session.stage = "number"
                if self.session.calls:
                    self.session.calls.update(self.session.call_number, "Dial tone")
                self.session.deadline = time.monotonic() + 45
                print(f"{utc()} {self.account_name}: call confirmed. Dial destination followed by #.")
            else:
                print(f"{utc()} {self.account_name}: call confirmed.")

    def onDtmfDigit(self, prm):
        b = self.session
        if self.finished or b is None:
            return
        if self is b.incoming and b.stage == "number":
            self.stop_prompt()
            b.digit(prm.digit)
            return
        if b.stage not in ("ringing", "talk"):
            return

        # RTP telephone events terminate at each SIP leg; relay them explicitly.
        if self is b.incoming:
            peer = b.outgoing
        elif self is b.outgoing:
            peer = b.incoming
        else:
            return
        if peer is None or peer.finished:
            return
        try:
            if not peer.isActive():
                return
            if b.stage == "ringing":
                # A linked-network gateway may provide a second dial tone
                # through early media, before the outbound call is confirmed.
                try:
                    self.getAudioMedia(-1)
                    peer.getAudioMedia(-1)
                except pj.Error:
                    return  # Do not relay digits before both audio legs exist.
            peer.dialDtmf(prm.digit)
        except pj.Error as exc:
            print(f"{utc()} DTMF forwarding to {peer.account_name} failed "
                  f"(PJSIP {exc.status}).", flush=True)
            return
        # Avoid logging keypad digits, which may contain access PINs.
        print(f"{utc()} DTMF forwarded: {self.account_name} -> "
              f"{peer.account_name}.", flush=True)

    def onCallMediaState(self, prm):
        if self.session and self in (self.session.incoming, self.session.outgoing):
            self.session.update_media()


class Account(pj.Account):
    def __init__(self, bridge, name):
        super().__init__()
        self.bridge = bridge
        self.name = name

    def onRegState(self, prm):
        print(f"{utc()} {self.name}: SIP registration {prm.code}")

    def onIncomingCall(self, prm):
        call = Leg(self, prm.callId)
        b = self.bridge
        print(f"{utc()} Incoming call on {self.name} ({len(b.sessions)} active sessions).")
        if not b.accepting or len(b.sessions) >= b.max_sessions:
            print(f"{utc()} Rejecting call: bridge busy (486).")
            if b.calls and b.accepting:
                b.calls.start(self.name, busy=True)
            b.rejected.append(call)
            try:
                call.answer(options(486))
            except pj.Error:
                if not call.isActive():
                    call.finished = True
            return
        session = CallSession(b, self.name)
        call.session = session
        b.sessions.append(session)
        b = session
        b.incoming = call
        b.stage = "answering"
        b.buffer = ""
        b.deadline = time.monotonic() + 40
        print(f"{utc()} {self.name}: answering.")
        try:
            call.answer(options(200))
        except pj.Error as exc:
            print(f"{utc()} Failed to answer on {self.name}: PJSIP error {exc.status}.")
            b.outcome = "Failed"
            b.stage = "end"
            return


class CallSession:
    def __init__(self, bridge, source):
        self.calls = bridge.calls
        self.call_number = self.calls.start(source) if self.calls else None
        self.outcome = None
        self.domains = bridge.domains
        self.accounts = bridge.accounts
        self.target = "HOIP" if source == "HAMNET" else "HAMNET"
        self.incoming = self.outgoing = None
        self.stage = "idle"
        self.buffer = ""
        self.deadline = 0

    def digit(self, digit):
        if self.stage != "number":
            return
        if digit != "#":
            if not re.fullmatch(r"[0-9]", digit) or len(self.buffer) >= 32:
                print(f"{utc()} {self.target}: invalid destination digit or length.")
                self.outcome = "Invalid number"
                self.stage = "end"
                return
            self.buffer += digit
            return
        value, self.buffer = self.buffer, ""
        if re.fullmatch(r"[0-9]{2,32}" if self.target == "HOIP" else r"[0-9]{8,32}", value):
            self.buffer = value
            self.stage = "dial"
        else:
            print(f"{utc()} {self.target}: invalid destination length ({len(value)} digits).")
            self.outcome = "Invalid number"
            self.stage = "end"

    def update_media(self):
        if not self.incoming or not self.outgoing:
            return
        if self.stage not in ("ringing", "talk"):
            return
        try:
            a = self.incoming.getAudioMedia(-1)
            b = self.outgoing.getAudioMedia(-1)
        except pj.Error:
            return  # The other leg does not have active audio yet.
        try:
            a.startTransmit(b)
            b.startTransmit(a)
        except pj.Error:
            self.outcome = "Failed"
            self.stage = "end"
            print("Failed to connect audio streams.")

    def tick(self):
        if self.incoming is None and self.outgoing is None:
            return
        if any(c and c.finished for c in (self.incoming, self.outgoing)):
            self.stage = "end"
        if self.incoming:
            if self.stage == "number" and not self.buffer:
                self.incoming.prompt(self.stage)
            elif self.incoming.player is not None:
                self.incoming.stop_prompt()
        if self.stage == "dial":
            print(f"{utc()} Dialing destination through {self.target}.")
            self.stage = "ringing"
            if self.calls:
                self.calls.update(self.call_number, "Calling", self.buffer)
            self.deadline = time.monotonic() + 60
            self.outgoing = Leg(self.accounts[self.target], session=self)
            try:
                self.outgoing.makeCall(f"sip:{self.buffer}@{self.domains[self.target]}", options())
            except pj.Error:
                self.outcome = "Failed"
                self.stage = "end"
                if not self.outgoing.isActive():
                    self.outgoing.finished = True
            self.buffer = ""
        if self.stage == "ringing":
            try:
                confirmed = self.outgoing.getInfo().state == pj.PJSIP_INV_STATE_CONFIRMED
            except pj.Error:
                self.stage = "end"
            else:
                if confirmed:
                    self.stage = "talk"
                    if self.calls:
                        self.calls.update(self.call_number, "Connected")
                    self.update_media()
        if self.stage not in ("talk", "end") and time.monotonic() >= self.deadline:
            self.outcome = "Timed out"
            self.stage = "end"
        if self.stage == "end":
            if self.call_number is not None:
                self.calls.finish(self.call_number, self.outcome)
                self.call_number = None
            for call in (self.incoming, self.outgoing):
                if call and not call.finished:
                    if call.isActive():
                        try:
                            call.hangup(options())
                        except pj.Error:
                            pass  # The call may already be disconnecting.
                    else:
                        call.finished = True
            if all(not c or c.finished for c in (self.incoming, self.outgoing)):
                for call in (self.incoming, self.outgoing):
                    if call is not None:
                        call.session = None
                self.incoming = self.outgoing = None
                self.buffer = ""
                self.stage = "idle"


class Bridge:
    def __init__(self, domain, hoip_domain, max_sessions=2, calls=None):
        self.calls = calls
        self.domains = {"HAMNET": domain, "HOIP": hoip_domain}
        self.accounts = {}
        self.sessions = []
        self.rejected = []
        self.max_sessions = max_sessions
        self.accepting = True

    def tick(self):
        self.rejected[:] = [c for c in self.rejected if not c.finished]
        for session in list(self.sessions):
            try:
                session.tick()
            except pj.Error:
                session.outcome = "Failed"
                session.stage = "end"
                print(f"{utc()} SIP session error; ending affected session.")
            if session.stage == "idle":
                self.sessions.remove(session)

    def shutdown(self):
        self.accepting = False
        for session in self.sessions:
            session.stage = "end"
            for call in (session.incoming, session.outgoing):
                if call is not None:
                    call.stop_prompt()


def create_udp_transport(ep, local_ip="", port=0):
    transport = pj.TransportConfig()
    transport.boundAddress = local_ip
    transport.port = port
    return ep.transportCreate(pj.PJSIP_TRANSPORT_UDP, transport)


def configure_routes(ep, hamnet, hoip, gateway_port, client_port):
    hoip.sipConfig.transportId = create_udp_transport(ep)
    hamnet.sipConfig.transportId = create_udp_transport(ep, "127.0.0.1", client_port)
    hamnet.sipConfig.proxies.append(f"sip:127.0.0.1:{gateway_port};lr")
    hamnet.regConfig.proxyUse = 2  # PJSUA_REG_USE_ACC_PROXY
    hamnet.natConfig.iceEnabled = False
    hamnet.natConfig.turnEnabled = False
    hamnet.natConfig.contactRewriteUse = 1  # Learn the tunnel mapping from the registrar.
    hamnet.mediaConfig.rtcpMuxEnabled = False
    hamnet.mediaConfig.srtpUse = pj.PJMEDIA_SRTP_DISABLED
    hamnet.mediaConfig.transportConfig.boundAddress = "127.0.0.1"
    hamnet.mediaConfig.transportConfig.publicAddress = "127.0.0.1"


def run_bridge(hamnet_credentials, hoip_credentials, gateway_port=15061, client_port=15062, max_sessions=2, calls=None):
    hamnet_settings = hamnet_credentials.as_tuple()
    hoip_settings = hoip_credentials.as_tuple()
    b = Bridge(hamnet_settings[0], hoip_settings[0], max_sessions, calls)
    prompt_dir = TemporaryDirectory()
    b.prompts = write_prompts(prompt_dir.name)
    ep = pj.Endpoint()
    ep.libCreate()
    accounts = []
    try:
        cfg = pj.EpConfig()
        cfg.uaConfig.maxCalls = 2 * max_sessions + 2
        cfg.uaConfig.threadCnt = 0
        cfg.uaConfig.mainThreadOnly = True
        cfg.logConfig.msgLogging = 0
        cfg.logConfig.level = 0
        cfg.logConfig.consoleLevel = 0
        print(f"{utc()} Starting bridge. HAMNET gateway 127.0.0.1:{gateway_port}", flush=True)
        ep.libInit(cfg)
        hoip_cfg = account_config(*hoip_settings)
        hamnet_cfg = account_config(*hamnet_settings)
        configure_routes(ep, hamnet_cfg, hoip_cfg, gateway_port, client_port)
        ep.libStart()
        ep.audDevManager().setNullDev()
        for name, account_cfg in [("HAMNET", hamnet_cfg), ("HOIP", hoip_cfg)]:
            account = Account(b, name)
            accounts.append(account)
            b.accounts[name] = account
            account.create(account_cfg)
        print("Waiting for calls. Ctrl+C to exit.")
        while True:
            ep.libHandleEvents(25)
            b.tick()
    finally:
        b.shutdown()
        ep.hangupAllCalls()
        for _ in range(20):
            ep.libHandleEvents(25)
            b.tick()
        for session in b.sessions:
            for call in (session.incoming, session.outgoing):
                if call is not None:
                    call.session = None
            session.incoming = session.outgoing = None
        call = None
        b.sessions.clear()
        b.accounts.clear()
        b.rejected.clear()
        for account in accounts:
            account.shutdown()
        accounts.clear()
        account = None
        gc.collect()
        ep.libDestroy()
        prompt_dir.cleanup()

