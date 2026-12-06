"""PJSUA2 bidirectional call bridge (native dependency)."""
from datetime import datetime, timezone
import gc
from tempfile import TemporaryDirectory
import re
import time
from hmac import compare_digest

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
    def __init__(self, account, call_id=pj.PJSUA_INVALID_ID):
        super().__init__(account, call_id)
        self.account_name = account.name
        self.bridge = account.bridge
        self.finished = False
        self.prompt_stage = None
        self.player = None

    def prompt(self, stage):
        if self.prompt_stage == stage:
            return
        try:
            media = self.getAudioMedia(-1)
        except pj.Error:
            return  # Retry when the audio stream becomes active.
        try:
            player = pj.AudioMediaPlayer()
            player.createPlayer(self.bridge.prompts[stage], pj.PJMEDIA_FILE_NO_LOOP)
            player.startTransmit(media)
            self.player = player
            self.prompt_stage = stage
        except pj.Error as exc:
            print(f"{utc()} Aviso: tom indisponível (PJSIP {exc.status}).")

    def onCallState(self, prm):
        info = self.getInfo()
        if info.state == pj.PJSIP_INV_STATE_DISCONNECTED:
            self.finished = True
            print(f"{utc()} {self.account_name}: chamada terminada (SIP {info.lastStatusCode}).")
        elif info.state == pj.PJSIP_INV_STATE_CONFIRMED:
            if self is self.bridge.incoming and self.bridge.stage == "answering":
                self.bridge.stage = "pin"
                self.bridge.deadline = time.monotonic() + 40
                print(f"{utc()} {self.account_name}: chamada confirmada. Marcar PIN# e depois destino#.")
            else:
                print(f"{utc()} {self.account_name}: chamada confirmada.")

    def onDtmfDigit(self, prm):
        if self is self.bridge.incoming and self.bridge.stage in ("pin", "number"):
            self.bridge.digit(prm.digit)

    def onCallMediaState(self, prm):
        if self in (self.bridge.incoming, self.bridge.outgoing):
            self.bridge.update_media()


class Account(pj.Account):
    def __init__(self, bridge, name):
        super().__init__()
        self.bridge = bridge
        self.name = name

    def onRegState(self, prm):
        print(f"{utc()} {self.name}: registo SIP {prm.code}")

    def onIncomingCall(self, prm):
        call = Leg(self, prm.callId)
        b = self.bridge
        print(f"{utc()} Chamada recebida na conta {self.name} (estado da ponte: {b.stage}).")
        if b.incoming or b.outgoing:
            print(f"{utc()} A rejeitar chamada: ponte ocupada (486).")
            b.rejected.append(call)
            try:
                call.answer(options(486))
            except pj.Error:
                if not call.isActive():
                    call.finished = True
            return
        b.target = "HOIP" if self.name == "HAMNET" else "HAMNET"
        b.incoming = call
        b.stage = "answering"
        b.buffer = ""
        b.deadline = time.monotonic() + 40
        print(f"{utc()} {self.name}: a tentar atender.")
        try:
            call.answer(options(200))
        except pj.Error as exc:
            print(f"{utc()} Falha ao atender na conta {self.name}: erro PJSIP {exc.status}.")
            b.stage = "end"
            return


class Bridge:
    def __init__(self, pin, domain, hoip_domain):
        self.pin = pin
        self.domains = {"HAMNET": domain, "HOIP": hoip_domain}
        self.accounts = {}
        self.target = None
        self.incoming = self.outgoing = None
        self.rejected = []
        self.stage = "idle"
        self.buffer = ""
        self.deadline = 0

    def digit(self, digit):
        if self.stage not in ("pin", "number"):
            return
        if digit != "#":
            if not re.fullmatch(r"[0-9]", digit) or len(self.buffer) >= 32:
                self.stage = "end"
                return
            self.buffer += digit
            return
        value, self.buffer = self.buffer, ""
        if self.stage == "pin":
            self.stage = "number" if compare_digest(value, self.pin) else "end"
            print("PIN aceite." if self.stage == "number" else "PIN recusado.", flush=True)
            self.deadline = time.monotonic() + 45
        elif re.fullmatch(r"[0-9]{6}" if self.target == "HOIP" else r"[0-9]{8,32}", value):
            self.buffer = value
            self.stage = "dial"
        else:
            self.stage = "end"

    def update_media(self):
        if not self.incoming or not self.outgoing:
            return
        if self.stage != "talk":
            return
        try:
            a = self.incoming.getAudioMedia(-1)
            b = self.outgoing.getAudioMedia(-1)
        except pj.Error:
            return  # O outro canal ainda não tem áudio ativo.
        try:
            a.startTransmit(b)
            b.startTransmit(a)
        except pj.Error:
            self.stage = "end"
            print("Falha ao unir os canais de áudio.")

    def tick(self):
        self.rejected[:] = [c for c in self.rejected if not c.finished]
        if self.incoming is None and self.outgoing is None:
            return
        if any(c and c.finished for c in (self.incoming, self.outgoing)):
            self.stage = "end"
        if self.stage in ("pin", "number"):
            self.incoming.prompt(self.stage)
        if self.stage == "dial":
            print(f"{utc()} A marcar o destino pela conta {self.target}.")
            self.stage = "ringing"
            self.deadline = time.monotonic() + 60
            self.outgoing = Leg(self.accounts[self.target])
            try:
                self.outgoing.makeCall(f"sip:{self.buffer}@{self.domains[self.target]}", options())
            except pj.Error:
                self.stage = "end"
                if not self.outgoing.isActive():
                    self.outgoing.finished = True
            self.buffer = ""
        if self.stage == "ringing" and self.outgoing.getInfo().state == pj.PJSIP_INV_STATE_CONFIRMED:
            self.stage = "talk"
            self.update_media()
        if self.stage != "talk" and time.monotonic() >= self.deadline:
            self.stage = "end"
        if self.stage == "end":
            for call in (self.incoming, self.outgoing):
                if call and not call.finished:
                    if call.isActive():
                        try:
                            call.hangup(options())
                        except pj.Error:
                            pass  # Pode já estar a desligar.
                    else:
                        call.finished = True
            if all(not c or c.finished for c in (self.incoming, self.outgoing)):
                self.incoming = self.outgoing = None
                self.buffer = ""
                self.stage = "idle"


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


def run_bridge(hamnet_credentials, hoip_credentials, pin, gateway_port=15061, client_port=15062):
    hamnet_settings = hamnet_credentials.as_tuple()
    hoip_settings = hoip_credentials.as_tuple()
    b = Bridge(pin, hamnet_settings[0], hoip_settings[0])
    prompt_dir = TemporaryDirectory()
    b.prompts = write_prompts(prompt_dir.name)
    ep = pj.Endpoint()
    ep.libCreate()
    accounts = []
    try:
        cfg = pj.EpConfig()
        cfg.uaConfig.threadCnt = 0
        cfg.uaConfig.mainThreadOnly = True
        cfg.logConfig.msgLogging = 0
        cfg.logConfig.level = 0
        cfg.logConfig.consoleLevel = 0
        print(f"{utc()} Início da ponte. Gateway HAMNET 127.0.0.1:{gateway_port}", flush=True)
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
        print("A aguardar chamadas. Ctrl+C para sair.")
        while True:
            ep.libHandleEvents(25)
            b.tick()
    finally:
        ep.hangupAllCalls()
        for _ in range(20):
            ep.libHandleEvents(25)
        b.incoming = b.outgoing = None
        b.accounts.clear()
        b.rejected.clear()
        for account in accounts:
            account.shutdown()
        accounts.clear()
        account = None
        gc.collect()
        ep.libDestroy()
        prompt_dir.cleanup()

