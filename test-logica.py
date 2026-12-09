"""Test della logica CLI e di trasferimento con una sessione finta.
Nessun dispositivo, nessuna rete.

    python test-logica.py
"""
import ast
import hashlib
import importlib.util
import os
import re
import shutil
import socket
import string
import sys
import tempfile
import time
import types

import scp

sys.dont_write_bytecode = True          # niente __pycache__ nella cartella

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "FileTrasf-inator.py")

spec = importlib.util.spec_from_file_location("ft", TARGET)
ft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ft)

errors = []
logs = []


def check(label, fn):
    try:
        fn()
        print(f"  ok   {label}")
    except Exception as e:
        errors.append(f"{label}: {type(e).__name__}: {e}")
        print(f"  FAIL {label}: {type(e).__name__}: {e}")


class FakeConn:
    """Finto netmiko: risposte programmabili, registra i comandi inviati."""

    def __init__(self, responses=None, config_reply=""):
        self.responses = responses or {}
        self.config_reply = config_reply    # quello che l'apparato risponde in config
        self.sent_config = []
        self.sent_commands = []
        self.enabled = False
        self.disconnected = False

    def enable(self):
        self.enabled = True

    def send_command(self, cmd, **kw):
        self.sent_commands.append(cmd)
        for key, val in self.responses.items():
            if key in cmd:
                return val
        return ""

    def send_command_timing(self, cmd, **kw):
        return self.send_command(cmd)

    def send_config_set(self, cmds):
        self.sent_config.extend(cmds)
        return self.config_reply

    def disconnect(self):
        self.disconnected = True


class ConnVecchia(FakeConn):
    """netmiko 3.x: send_command non conosce read_timeout e si offende."""

    def send_command(self, cmd, read_timeout=None, **kw):
        if read_timeout is not None:
            raise TypeError("send_command() got an unexpected keyword argument 'read_timeout'")
        return super().send_command(cmd, **kw)


class FakeCtx:
    def __init__(self, cmds, fs="flash:/", host="10.0.0.1"):
        self.cmds = cmds
        self.fs = fs
        self.host = host

    def netmiko_params(self):
        return {"host": self.host}


def session(cmds_key, responses, decide=True, config_reply=""):
    cmds = ft.DEVICE_COMMANDS[cmds_key]
    s = ft.DeviceSession(FakeCtx(cmds), logs.append, lambda *_: decide)
    s.conn = FakeConn(responses, config_reply)
    return s


IOS = "cisco_ios"
# Come risponde IOS a un comando che non accetta. send_config_set e
# send_command non sollevano niente: restituiscono questo testo e basta.
RIFIUTO = "% Invalid input detected at '^' marker."

# --- SCP server ------------------------------------------------------------
def scp_gia_attivo():
    s = session(IOS, {"ip scp server": "ip scp server enable"})
    assert s.ensure_scp() == [], "non deve applicare nulla"
    assert s.conn.sent_config == [], s.conn.sent_config
check("SCP gia' attivo: nessuna modifica", scp_gia_attivo)


def scp_assente_si():
    s = session(IOS, {"ip scp server": ""}, decide=True)
    applied = s.ensure_scp()
    assert applied == ["ip scp server enable"], applied
    assert s.conn.sent_config == ["ip scp server enable"], s.conn.sent_config
check("SCP assente + conferma: abilitato e tracciato", scp_assente_si)


def scp_assente_no():
    s = session(IOS, {"ip scp server": ""}, decide=False)
    assert s.ensure_scp() == []
    assert s.conn.sent_config == [], "rifiutando non deve scrivere nulla"
check("SCP assente + rifiuto: nessuna modifica", scp_assente_no)


def scp_marker_esatto():
    # una riga di commento che contiene la stringa non deve valere come attiva
    s = session(IOS, {"ip scp server": "! ip scp server enable e' disattivo"}, decide=False)
    assert s.ensure_scp() == []
    assert s.conn.sent_config == []
    # ma la riga esatta si'
    s2 = session(IOS, {"ip scp server": "  ip scp server enable  "})
    assert s2.ensure_scp() == []
    assert s2.conn.sent_config == [], "riga esatta = gia' attivo, niente da fare"
check("marker SCP confrontato per riga esatta", scp_marker_esatto)


def scp_piattaforma_non_supportata():
    s = session("juniper_junos", {})
    assert s.ensure_scp() == []
    assert s.conn.sent_config == [], "mai comandi di config su piattaforme non verificate"
    assert s.conn.sent_commands == [], "nessun comando inviato"
check("piattaforma non verificata: nessun comando", scp_piattaforma_non_supportata)


def scp_rifiutato():
    """L'apparato rifiuta il comando: niente "✔ abilitato" e niente da
    ripristinare, perche' a bordo non e' cambiato niente."""
    logs.clear()
    s = session(IOS, {"ip scp server": ""}, decide=True, config_reply=RIFIUTO)
    assert s.ensure_scp() == [], "un comando rifiutato risulta applicato"
    assert not any("✔" in l for l in logs), logs
    assert any("rifiutat" in l for l in logs), logs
check("SCP: abilitazione rifiutata dall'apparato", scp_rifiutato)


# --- AAA -------------------------------------------------------------------
def aaa_senza_new_model():
    s = session(IOS, {"include aaa": ""}, decide=True)
    assert s.ensure_aaa() == []
    assert s.conn.sent_config == [], "MAI configurare aaa new-model da remoto"
check("AAA senza new-model: non tocca nulla (anti-lockout)", aaa_senza_new_model)


def aaa_new_model_spento():
    """Con la AAA spenta IOS mostra "no aaa new-model" nella running-config.
    Fino alla 5.3.1 la riga passava per "aaa new-model": invece delle
    istruzioni da dare a mano, il programma chiedeva di applicare la authz."""
    logs.clear()
    s = session(IOS, {"include aaa": "no aaa new-model"}, decide=True)
    assert s.ensure_aaa() == []
    assert s.conn.sent_config == [], s.conn.sent_config
    assert any("aaa new-model" in l and "non configurato" in l for l in logs), logs
check("AAA con 'no aaa new-model': non configurata, istruzioni a mano", aaa_new_model_spento)


def aaa_new_model_senza_authz():
    s = session(IOS, {"include aaa": "aaa new-model"}, decide=True)
    applied = s.ensure_aaa()
    assert applied == [ft.AAA_AUTHZ_CMD], applied
    assert s.conn.sent_config == [ft.AAA_AUTHZ_CMD], s.conn.sent_config
check("AAA con new-model, manca authz + conferma: applicata", aaa_new_model_senza_authz)


def aaa_rifiutata():
    s = session(IOS, {"include aaa": "aaa new-model"}, decide=False)
    assert s.ensure_aaa() == []
    assert s.conn.sent_config == []
check("AAA rifiutata: nessuna modifica", aaa_rifiutata)


def aaa_gia_ok():
    s = session(IOS, {"include aaa": "aaa new-model\naaa authorization exec default local"})
    assert s.ensure_aaa() == []
    assert s.conn.sent_config == []
check("AAA gia' a posto: nessuna modifica", aaa_gia_ok)


def aaa_non_richiesta():
    s = session("cisco_nxos", {}, decide=True)
    assert s.ensure_aaa() == []
    assert s.conn.sent_commands == [], "su NX-OS non deve nemmeno chiedere"
check("AAA non pertinente alla piattaforma: saltata", aaa_non_richiesta)


def aaa_rifiutata_dall_apparato():
    logs.clear()
    s = session(IOS, {"include aaa": "aaa new-model"}, decide=True,
                config_reply="Command authorization failed.")
    assert s.ensure_aaa() == [], "un comando rifiutato risulta applicato"
    assert not any("✔" in l for l in logs), logs
check("AAA: comando rifiutato dall'apparato", aaa_rifiutata_dall_apparato)


# --- listing e delete ------------------------------------------------------
def listing_ok():
    out = ("    1  -rw-  4142  Aug 11 2025 10:00:00 +02:00  config.text\n"
           "2149355520 bytes total (1804251136 bytes free)")
    s = session(IOS, {"dir ": out})
    raw, entries, free = s.listing()
    assert s.conn.sent_commands == ["dir flash:/"], s.conn.sent_commands
    assert len(entries) == 1 and entries[0]["name"] == "config.text"
    assert free == 1804251136
check("listing: comando e parsing", listing_ok)


def listing_non_supportato():
    s = session("generic", {})
    assert s.listing() == ("", [], None)
    assert s.conn.sent_commands == []
check("listing non supportato: nessun comando", listing_non_supportato)


def delete_ok():
    s = session(IOS, {})
    assert s.delete("flash:/x.bin") is True
    assert s.conn.sent_commands == ["delete /force flash:/x.bin"], s.conn.sent_commands
check("delete: template corretto", delete_ok)


def delete_non_supportato():
    s = session("huawei", {})
    assert s.delete("flash:/x.bin") is False
    assert s.conn.sent_commands == []
check("delete non supportato: nessun comando", delete_non_supportato)


def delete_template_per_piattaforma():
    for key, atteso in (("cisco_nxos", "delete bootflash:/x.bin no-prompt"),
                        ("cisco_asa", "delete /noconfirm disk0:/x.bin"),
                        ("linux", "rm -f /tmp/x.bin")):
        s = session(key, {})
        path = {"cisco_nxos": "bootflash:/x.bin", "cisco_asa": "disk0:/x.bin",
                "linux": "/tmp/x.bin"}[key]
        s.delete(path)
        assert s.conn.sent_commands == [atteso], (key, s.conn.sent_commands)
check("delete: template per ogni piattaforma", delete_template_per_piattaforma)


def delete_rifiutato():
    logs.clear()
    s = session(IOS, {"delete": "%Error deleting flash:/x.bin (No such file or directory)"})
    assert s.delete("flash:/x.bin") is False, "errore dell'apparato preso per rimozione riuscita"
    assert not any("✔" in l for l in logs), logs
check("delete: errore dell'apparato non vale come rimosso", delete_rifiutato)


# --- verifica del checksum -------------------------------------------------
MD5_OK = "d41d8cd98f00b204e9800998ecf8427e"
MD5_ALTRO = "0123456789abcdef0123456789abcdef"


def verifica_conferma():
    s = session(IOS, {"verify": f"Verified (flash:/img.bin) = {MD5_OK}"})
    esito, _ = s.verifica("flash:/img.bin", MD5_OK, "md5")
    assert esito is True, esito
    assert s.conn.sent_commands == [f"verify /md5 flash:/img.bin {MD5_OK}"], s.conn.sent_commands
check("verifica: comando mandato e conferma letta", verifica_conferma)


def verifica_smentisce():
    s = session(IOS, {"verify": f"%Error verifying flash:/img.bin\n"
                                f"Computed signature = {MD5_ALTRO}\n"
                                f"Submitted signature = {MD5_OK}"})
    esito, dettaglio = s.verifica("flash:/img.bin", MD5_OK, "md5")
    assert esito is False, esito
    assert "non corrispondente" in dettaglio, dettaglio
check("verifica: hash diverso, trasferimento da rifare", verifica_smentisce)


def verifica_non_riconosciuta():
    """Comando non capito dall'apparato: l'esito e' 'non lo so', non 'ok'."""
    s = session(IOS, {"verify": "% Invalid input detected at '^' marker."})
    esito, dettaglio = s.verifica("flash:/img.bin", MD5_OK, "md5")
    assert esito is None, esito
    assert "non riconosciuto" in dettaglio, dettaglio
check("verifica: risposta incomprensibile non vale un ok", verifica_non_riconosciuta)


def verifica_piattaforma_senza_comando():
    s = session("juniper_junos", {})
    esito, _ = s.verifica("/var/tmp/img.bin", MD5_OK, "md5")
    assert esito is None, esito
    assert s.conn.sent_commands == [], s.conn.sent_commands
check("verifica non supportata: nessun comando mandato", verifica_piattaforma_senza_comando)


def verifica_template_per_piattaforma():
    """Ogni piattaforma ha la sua sintassi: su NX-OS e Linux l'hash si fa
    calcolare e il confronto lo fa il programma."""
    attesi = {
        "cisco_ios": f"verify /md5 flash:/img.bin {MD5_OK}",
        "cisco_asa": f"verify /md5 flash:/img.bin {MD5_OK}",
        "cisco_nxos": "show file flash:/img.bin md5sum",
        "linux": "md5sum flash:/img.bin",
    }
    for piattaforma, atteso in attesi.items():
        s = session(piattaforma, {})
        s.verifica("flash:/img.bin", MD5_OK, "md5")
        assert s.conn.sent_commands == [atteso], (piattaforma, s.conn.sent_commands)
check("verifica: comando giusto per ogni piattaforma", verifica_template_per_piattaforma)


def verifica_su_netmiko_vecchio():
    """Su netmiko 3.x read_timeout non esiste: il comando va mandato lo stesso.

    Senza la seconda strada, con netmiko 3.x la verifica fallirebbe sempre con
    un TypeError, e il programma dichiara di funzionare con tutte e due.
    """
    s = session(IOS, {})
    s.conn = ConnVecchia({"verify": f"Verified (flash:/img.bin) = {MD5_OK}"})
    esito, _ = s.verifica("flash:/img.bin", MD5_OK, "md5")
    assert esito is True, esito
check("verifica: attesa lunga anche con netmiko 3.x", verifica_su_netmiko_vecchio)


def linux_nomi_quotati():
    """Su Linux il comando lo legge una shell: un nome con ; o $( ) preso
    dall'elenco dei file non deve diventare un secondo comando."""
    s = session("linux", {})
    s.delete("/tmp/x;reboot")
    s.verifica("/tmp/$(id).bin", MD5_OK, "md5")
    assert s.conn.sent_commands == ["rm -f '/tmp/x;reboot'", "md5sum '/tmp/$(id).bin'"], \
        s.conn.sent_commands
check("Linux: nomi di file quotati per la shell", linux_nomi_quotati)


def verifica_della_copia_scaricata():
    """In download l'hash si calcola sulla copia arrivata sul PC."""
    tmp = os.path.join(tempfile.gettempdir(), "ft_hash_test.bin")
    with open(tmp, "wb"):
        pass                                    # file vuoto: md5 = MD5_OK
    try:
        assert ft.hash_locale(tmp, "md5") == MD5_OK
        assert ft.verifica_locale(tmp, MD5_OK, "md5", logs.append)[0] is True
        assert ft.verifica_locale(tmp, MD5_ALTRO, "md5", logs.append)[0] is False
        sha = hashlib.sha512(b"").hexdigest()
        assert ft.verifica_locale(tmp, sha, "sha512", logs.append)[0] is True
    finally:
        os.remove(tmp)
check("verifica in download: hash della copia sul PC", verifica_della_copia_scaricata)


# --- enable mode -----------------------------------------------------------
def enable_mode():
    ft.ConnectHandler = lambda **kw: FakeConn()
    for key, atteso in (("cisco_ios", True), ("cisco_nxos", False),
                        ("juniper_junos", False), ("linux", False)):
        s = ft.DeviceSession(FakeCtx(ft.DEVICE_COMMANDS[key]), logs.append, lambda *_: True)
        s.connect()
        assert s.conn.enabled is atteso, f"{key}: enable={s.conn.enabled}, atteso {atteso}"
check("enable mode solo dove serve", enable_mode)


def enable_fallito_chiude_la_ssh():
    """Enable password sbagliata: la SSH aperta va chiusa, non abbandonata.

    Chi chiama connect() non riceve l'oggetto quando solleva, quindi non
    potrebbe chiuderla lui: su un apparato a sessione singola resterebbe
    occupata l'unica vty fino al suo timeout, e il test dopo fallirebbe per
    un motivo che non c'entra.
    """
    class EnableKo(FakeConn):
        def enable(self):
            raise ValueError("Failed to enter enable mode")

    creati = []

    def crea(**kw):
        creati.append(EnableKo())
        return creati[-1]

    ft.ConnectHandler = crea
    s = ft.DeviceSession(FakeCtx(ft.DEVICE_COMMANDS[IOS]), logs.append, lambda *_: True)
    try:
        s.connect()
        raise AssertionError("doveva sollevare")
    except ValueError:
        pass
    assert creati and creati[0].disconnected, "SSH lasciata aperta con l'enable fallito"
    assert s.conn is None
check("enable fallito: la SSH viene chiusa", enable_fallito_chiude_la_ssh)


# --- restore_config con retry ---------------------------------------------
def restore_retry():
    tentativi = {"n": 0}

    def flaky(**kw):
        tentativi["n"] += 1
        if tentativi["n"] < 3:
            raise OSError("vty occupata")
        return FakeConn()

    ft.ConnectHandler = flaky
    ok = ft.restore_config(FakeCtx(ft.DEVICE_COMMANDS[IOS]),
                           ["no ip scp server enable"], logs.append, attempts=3, delay=0)
    assert ok is True, "deve riuscire al terzo tentativo"
    assert tentativi["n"] == 3, tentativi
check("ripristino: riesce dopo 2 fallimenti", restore_retry)


def restore_esaurisce():
    def sempre_ko(**kw):
        raise OSError("vty occupata")
    ft.ConnectHandler = sempre_ko
    logs.clear()
    ok = ft.restore_config(FakeCtx(ft.DEVICE_COMMANDS[IOS]),
                           ["no ip scp server enable"], logs.append, attempts=2, delay=0)
    assert ok is False
    assert any("ATTENZIONE" in l for l in logs), "deve avvisare che la config resta a bordo"
    assert any("no ip scp server enable" in l for l in logs)
check("ripristino fallito: avvisa che la config resta", restore_esaurisce)


def restore_niente_da_fare():
    chiamate = {"n": 0}
    def conta(**kw):
        chiamate["n"] += 1
        return FakeConn()
    ft.ConnectHandler = conta
    assert ft.restore_config(FakeCtx(ft.DEVICE_COMMANDS[IOS]), [], logs.append) is True
    assert chiamate["n"] == 0, "senza comandi non deve nemmeno connettersi"
check("ripristino senza comandi: nessuna connessione", restore_niente_da_fare)


def restore_chiude_anche_se_fallisce():
    """Comando rifiutato: la SSH di quel tentativo va chiusa prima del prossimo.

    Altrimenti il tentativo dopo trova la vty occupata dal tentativo prima, e
    su un apparato a sessione singola i tre tentativi fallirebbero a catena
    per colpa del primo.
    """
    class ConfigKo(FakeConn):
        def send_config_set(self, cmds):
            raise OSError("comando rifiutato")

    creati = []

    def crea(**kw):
        creati.append(ConfigKo())
        return creati[-1]

    ft.ConnectHandler = crea
    ok = ft.restore_config(FakeCtx(ft.DEVICE_COMMANDS[IOS]),
                           ["no ip scp server enable"], logs.append, attempts=2, delay=0)
    assert ok is False
    assert len(creati) == 2, f"tentativi: {len(creati)}"
    assert all(c.disconnected for c in creati), "una sessione fallita e' rimasta aperta"
check("ripristino fallito: ogni tentativo chiude la sua SSH", restore_chiude_anche_se_fallisce)


def restore_rifiutato():
    """L'apparato rifiuta il comando di ripristino: e' un fallimento, e non si
    riprova, perche' lo rifiuterebbe uguale."""
    creati = []

    def crea(**kw):
        creati.append(FakeConn(config_reply=RIFIUTO))
        return creati[-1]

    ft.ConnectHandler = crea
    logs.clear()
    ok = ft.restore_config(FakeCtx(ft.DEVICE_COMMANDS[IOS]),
                           ["no ip scp server enable"], logs.append, attempts=3, delay=0)
    assert ok is False, "ripristino rifiutato dato per riuscito"
    assert len(creati) == 1, f"tentativi: {len(creati)}"
    assert creati[0].disconnected, "SSH lasciata aperta"
    assert any("ATTENZIONE" in l for l in logs), logs
    assert not any("✔" in l for l in logs), logs
check("ripristino rifiutato dall'apparato: fallito, senza riprovare", restore_rifiutato)


# --- TransferWorker --------------------------------------------------------
def progress_e_annullamento():
    visti = []
    w = ft.TransferWorker("h", "u", "p", 131072, 30, logs.append,
                          lambda pct, txt: visti.append((pct, txt)))
    w._start = __import__("time").time() - 2.0
    w._progress(b"img.bin", 1000, 1000)      # completo: passa sempre
    assert visti and visti[-1][0] == 100.0, visti
    assert "img.bin" in visti[-1][1] and "/s" in visti[-1][1], visti[-1][1]
    assert "rimanenti" in visti[-1][1]
    # annullamento: la callback deve interrompere il trasferimento
    w.cancel()
    try:
        w._progress(b"img.bin", 1000, 500)
        raise AssertionError("doveva sollevare InterruptedError")
    except InterruptedError:
        pass
check("progresso: velocita', ETA e annullamento", progress_e_annullamento)


def progress_throttle():
    visti = []
    w = ft.TransferWorker("h", "u", "p", 131072, 30, logs.append,
                          lambda pct, txt: visti.append(pct))
    w._start = __import__("time").time()
    for _ in range(50):
        w._progress("f", 1000, 500)          # 50 chiamate ravvicinate
    assert len(visti) == 1, f"throttle non attivo: {len(visti)} aggiornamenti"
check("progresso: throttle a 0.3s", progress_throttle)


def tolleranza_eof_finale():
    """EOF a fine corsa: accettato solo se tutti i byte erano gia' passati."""
    righe = []
    w = ft.TransferWorker("h", "u", "p", 131072, 30, righe.append, lambda *a: None)

    # nessun byte confermato: l'errore deve restare un errore
    assert w._tolerate_late_eof(EOFError()) is False

    # progresso arrivato a fine file: la chiusura tardiva e' tollerata
    w._start = __import__("time").time()
    w._progress("f", 1000, 1000)
    assert w._complete is True and w._size == 1000
    assert w._tolerate_late_eof(EOFError()) is True
    assert any("chiuso la sessione" in r for r in righe), righe

    # a meta' file resta un errore anche se il progresso c'e' stato
    w2 = ft.TransferWorker("h", "u", "p", 131072, 30, righe.append, lambda *a: None)
    w2._start = __import__("time").time()
    w2._progress("f", 1000, 400)
    assert w2._complete is False
    assert w2._tolerate_late_eof(EOFError()) is False
check("EOF tardivo tollerato solo a trasferimento completo", tolleranza_eof_finale)


class SCPFinto:
    """Al posto di SCPClient: scrive quello che gli si dice, riporta il
    progresso come fa scp e poi, se richiesto, solleva. Serve a provare
    download() per intero senza rete."""

    def __init__(self, worker, scritti, annunciati, errore=None, riportati=None):
        self.worker, self.scritti, self.annunciati, self.errore = worker, scritti, annunciati, errore
        # byte che il progresso dichiara passati: di solito quelli scritti
        self.riportati = len(scritti) if riportati is None else riportati

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, remote, local_path):
        with open(local_path, "wb") as fh:
            fh.write(self.scritti)
        if self.annunciati == 0:
            self.worker._progress(local_path, 1, 1)     # scp fa cosi' con i file vuoti
        else:
            self.worker._progress(local_path, self.annunciati, self.riportati)
        if self.errore:
            raise self.errore


VECCHIO = b"versione precedente"


def scarica(scritti, annunciati, errore=None, riportati=None):
    """download() sopra un file che esiste gia' con lo stesso nome.

    Restituisce (eccezione o None, contenuto finale del file o None, altri
    file rimasti nella cartella)."""
    cartella = tempfile.mkdtemp()
    dest = os.path.join(cartella, "img.bin")
    with open(dest, "wb") as fh:
        fh.write(VECCHIO)
    w = ft.TransferWorker("h", "u", "p", 131072, 30, logs.append, lambda *a: None)
    w._start = time.time()
    w._scp = lambda: SCPFinto(w, scritti, annunciati, errore, riportati)
    try:
        w.download("flash:/img.bin", dest)
        sollevata = None
    except BaseException as e:
        sollevata = e
    finale = None
    if os.path.exists(dest):
        with open(dest, "rb") as fh:
            finale = fh.read()
    resti = [n for n in os.listdir(cartella) if n != "img.bin"]
    shutil.rmtree(cartella, ignore_errors=True)
    return sollevata, finale, resti


def download_interrotto():
    """Errore a meta' download: il parziale sparisce, il file che c'era resta."""
    e, finale, resti = scarica(b"meta", 1000, scp.SCPException("Underlying channel was closed"))
    assert e is not None, "un download interrotto passa per riuscito"
    assert finale == VECCHIO, f"file precedente perso o rovinato: {finale!r}"
    assert not resti, f"rimasugli nella cartella: {resti}"
check("download interrotto: parziale rimosso, file precedente intatto", download_interrotto)


def download_eof_su_file_incompleto():
    """EOF a file incompleto: errore, anche se somiglia a una chiusura tardiva."""
    e, finale, resti = scarica(b"x" * 500, 1000, EOFError())
    assert isinstance(e, EOFError), repr(e)
    assert finale == VECCHIO, f"file precedente perso o rovinato: {finale!r}"
    assert not resti, resti
check("download: EOF a file incompleto resta un errore", download_eof_su_file_incompleto)


def download_eof_con_file_corto_su_disco():
    """Il progresso dice "tutto passato" ma sul disco il file e' piu' corto:
    l'EOF tardivo non si tollera. E' il controllo in piu' che il download ha
    rispetto all'upload, e il caso sopra non ci arriva (si ferma prima)."""
    e, finale, resti = scarica(b"x" * 500, 1000, EOFError(), riportati=1000)
    assert isinstance(e, EOFError), repr(e)
    assert finale == VECCHIO, f"file precedente perso o rovinato: {finale!r}"
    assert not resti, resti
check("download: EOF con il file corto sul disco resta un errore", download_eof_con_file_corto_su_disco)


def download_eof_su_file_completo():
    e, finale, resti = scarica(b"x" * 1000, 1000, EOFError())
    assert e is None, repr(e)
    assert finale == b"x" * 1000
    assert not resti, resti
check("download: EOF a file completo tollerato", download_eof_su_file_completo)


def download_riuscito():
    e, finale, resti = scarica(b"nuovo", 5)
    assert e is None, repr(e)
    assert finale == b"nuovo", finale
    assert not resti, resti
check("download riuscito: il file nuovo prende il posto del vecchio", download_riuscito)


def download_file_vuoto():
    """Un file vuoto sull'apparato e' un file come un altro."""
    e, finale, resti = scarica(b"", 0)
    assert e is None, repr(e)
    assert finale == b"", finale
    assert not resti, resti
check("download di un file vuoto: riuscito", download_file_vuoto)


# --- friendly_error --------------------------------------------------------
def errori_leggibili():
    import socket as sk
    casi = [
        (ft.paramiko.AuthenticationException("bad"), "Autenticazione fallita"),
        (sk.timeout("timed out"), "Timeout"),
        (OSError("Connection refused"), "rifiutata"),
        (OSError("No route to host, unreachable"), "irraggiungibile"),
        (OSError("Search pattern never detected"), "Device type"),
        (OSError("scp: Privilege denied"), "Privilege denied"),
        (OSError("No such file or directory"), "non trovato"),
        (OSError("Connection reset by peer"), "chiusa dal dispositivo"),
    ]
    for exc, atteso in casi:
        got = ft.friendly_error(exc)
        assert atteso.lower() in got.lower(), f"{exc!r} -> {got!r}, atteso ~{atteso!r}"
    # un errore sconosciuto passa inalterato
    assert ft.friendly_error(OSError("qualcosa di strano")) == "qualcosa di strano"
check("messaggi d'errore leggibili", errori_leggibili)


def errori_del_pc():
    """Un errore del PC va detto per quello che e'. Letto con le regole
    pensate per l'apparato, un file bloccato diventava "manca aaa
    authorization" e il tecnico andava a cercare sull'apparato."""
    import errno
    for exc in (PermissionError(errno.EACCES, "Permission denied", r"C:\immagini\img.bin"),
                FileNotFoundError(errno.ENOENT, "No such file or directory", r"C:\immagini\img.bin"),
                OSError(errno.ENOSPC, "No space left on device")):
        got = ft.friendly_error(exc)
        assert got.startswith("Errore sul PC"), f"{exc!r} -> {got!r}"
check("errori del PC non attribuiti all'apparato", errori_del_pc)


# --- coda: un dispositivo dall'inizio alla fine ----------------------------
# _process_host e' un metodo dell'App, ma della finestra usa solo il log e due
# flag: qui gira su un'App finta, con sessione CLI, worker SCP e ripristino
# sostituiti da controfigure che fanno quello che dice lo scenario S.
PASSWORD_SPIA = "Spia-Pw-9431"
S = {}


def scenario(**kw):
    base = dict(libero=10 ** 9, verifica=(True, "checksum md5 OK"), errore_upload=None,
                errore_connect=None, contenuto=b"", senza_conferma=False,
                ripristino_ok=True, applicati=["ip scp server enable"], fermo_prima=False,
                accettato=True)
    base.update(kw)
    base.update(worker=[], fs_listati=[], ripristini=[], sessioni=[])
    return base


class SessioneFinta:
    def __init__(self, ctx, log, decide):
        S["sessioni"].append(self)

    def connect(self):
        pass

    def ensure_scp(self):
        return list(S["applicati"])

    def ensure_aaa(self):
        return []

    def listing(self, fs=None):
        S["fs_listati"].append(fs)
        return "", [], S["libero"]

    def verifica(self, path, atteso, algo):
        if isinstance(S["verifica"], Exception):
            raise S["verifica"]
        return S["verifica"]

    def close(self):
        pass


class WorkerFinto:
    def __init__(self, host, username, password, *a):
        self.connesso = False
        self.senza_conferma = S["senza_conferma"]
        self.file_accettato = False
        S["worker"].append(self)

    def connect(self):
        if S["errore_connect"]:
            raise S["errore_connect"]
        self.connesso = True

    def upload(self, src, remote):
        # accettato=False: l'apparato rifiuta prima di ricevere il file
        self.file_accettato = S["accettato"]
        if S["errore_upload"]:
            raise S["errore_upload"]

    def download(self, remote, local):
        with open(local, "wb") as fh:
            fh.write(S["contenuto"])

    def disconnect(self):
        pass

    def cancel(self):
        pass


def ripristino_finto(ctx, comandi, log, **kw):
    S["ripristini"].append(list(comandi))
    return S["ripristino_ok"] or not comandi


class AppFinta:
    _process_host = ft.App._process_host
    _trasferisci_host = getattr(ft.App, "_trasferisci_host", None)

    def __init__(self):
        self._batch_stop = False
        self.worker = None
        self.righe = []
        self.bridge = types.SimpleNamespace(call=lambda *a: None)
        self.batch_status_var = types.SimpleNamespace(set=lambda *a: None)

    def log(self, messaggio, host=""):
        self.righe.append(messaggio)


SORGENTE_CODA = os.path.join(tempfile.gettempdir(), "ft_coda_up.bin")
with open(SORGENTE_CODA, "wb") as _fh:
    _fh.write(b"x" * 1000)


def ctx_coda(**kw):
    c = types.SimpleNamespace(
        host="10.0.0.1", cmds=ft.DEVICE_COMMANDS[IOS], operation="upload",
        upload_file=SORGENTE_CODA, upload_as="", fs="flash:/", download_name="img.bin",
        download_dir=tempfile.gettempdir(), username="tecnico", password=PASSWORD_SPIA,
        buff=131072, timeout=30, verify=False, verify_hash=MD5_OK, verify_algo="md5",
        auto_scp=True, auto_aaa=True, restore=True)
    for chiave, valore in kw.items():
        setattr(c, chiave, valore)
    return c


def in_coda(ctx, **kw):
    """Un giro di _process_host con le controfigure. (stato, dettaglio, log)"""
    global S
    S = scenario(**kw)
    app = AppFinta()
    app._batch_stop = S["fermo_prima"]
    originali = (ft.DeviceSession, ft.TransferWorker, ft.restore_config)
    ft.DeviceSession, ft.TransferWorker, ft.restore_config = SessioneFinta, WorkerFinto, ripristino_finto
    try:
        stato, dettaglio = app._process_host(ctx)
    finally:
        ft.DeviceSession, ft.TransferWorker, ft.restore_config = originali
    return stato, dettaglio, app.righe


def coda_spazio_insufficiente():
    stato, dettaglio, _ = in_coda(ctx_coda(), libero=10)
    assert stato == "ERRORE" and "spazio insufficiente" in dettaglio, (stato, dettaglio)
    assert not S["worker"], "il trasferimento non doveva nemmeno partire"
    assert S["ripristini"] == [["no ip scp server enable"]], S["ripristini"]
check("coda: spazio insufficiente, niente trasferimento, ripristino fatto", coda_spazio_insufficiente)


def coda_spazio_sconosciuto():
    stato, _, righe = in_coda(ctx_coda(), libero=None)
    assert stato == "OK", stato
    assert any("controllo saltato" in r for r in righe), righe
check("coda: spazio non riportato, lo dice e prosegue", coda_spazio_sconosciuto)


def coda_spazio_su_altro_filesystem():
    in_coda(ctx_coda(upload_as="usbflash0:img.bin"))
    assert S["fs_listati"] == ["usbflash0:"], S["fs_listati"]
check("coda: spazio letto sul filesystem di destinazione", coda_spazio_su_altro_filesystem)


def coda_fermata_prima_del_canale():
    stato, dettaglio, _ = in_coda(ctx_coda(), fermo_prima=True)
    assert stato == "ERRORE" and "annullato" in dettaglio, (stato, dettaglio)
    assert not any(w.connesso for w in S["worker"]), "canale SCP aperto dopo Ferma"
check("coda: Ferma prima del canale SCP, niente trasferimento", coda_fermata_prima_del_canale)


def coda_checksum_diverso():
    stato, _, _ = in_coda(ctx_coda(verify=True), verifica=(False, "checksum md5 non corrispondente"))
    assert stato == "ERRORE", stato
check("coda: checksum diverso = ERRORE", coda_checksum_diverso)


def coda_checksum_non_verificato():
    for esito in ((None, "esito della verifica non riconosciuto"), OSError("vty occupata")):
        stato, dettaglio, _ = in_coda(ctx_coda(verify=True), verifica=esito)
        assert stato == "ATTENZIONE", (esito, stato, dettaglio)
check("coda: checksum chiesto ma non verificato = ATTENZIONE, non OK", coda_checksum_non_verificato)


def coda_checksum_ok():
    stato, _, _ = in_coda(ctx_coda(verify=True))
    assert stato == "OK", stato
check("coda: checksum verificato = OK", coda_checksum_ok)


def coda_ripristino_fallito():
    stato, dettaglio, _ = in_coda(ctx_coda(), ripristino_ok=False)
    assert stato == "ATTENZIONE" and "ripristino" in dettaglio, (stato, dettaglio)
check("coda: ripristino fallito arriva al Riepilogo", coda_ripristino_fallito)


def coda_upload_fallito():
    stato, dettaglio, _ = in_coda(ctx_coda(), errore_upload=OSError("Connection reset by peer"))
    assert stato == "ERRORE", stato
    assert "flash:/ft_coda_up.bin" in dettaglio, f"file incompleto a bordo non segnalato: {dettaglio}"
    assert S["ripristini"] == [["no ip scp server enable"]], "ripristino saltato su upload fallito"
check("coda: upload fallito, file incompleto segnalato e ripristino fatto", coda_upload_fallito)


def coda_upload_rifiutato():
    """Rifiutato prima che l'apparato accetti il file ("Privilege denied"):
    a bordo non e' cambiato niente, e il Riepilogo non deve dire di andare a
    togliere un file incompleto che potrebbe essere quello buono."""
    stato, dettaglio, righe = in_coda(ctx_coda(), errore_upload=OSError("Privilege denied"),
                                      accettato=False)
    assert stato == "ERRORE", stato
    assert "incompleto" not in dettaglio, dettaglio
    assert not any("incompleto" in r for r in righe), righe
check("coda: upload rifiutato prima del file, nessun file incompleto", coda_upload_rifiutato)


def coda_senza_conferma_finale():
    stato, dettaglio, _ = in_coda(ctx_coda(), senza_conferma=True)
    assert stato == "ATTENZIONE" and "conferma" in dettaglio, (stato, dettaglio)
    stato, _, _ = in_coda(ctx_coda(verify=True), senza_conferma=True)
    assert stato == "OK", "con il checksum verificato la conferma mancante non conta"
check("coda: upload senza conferma finale = ATTENZIONE", coda_senza_conferma_finale)


def coda_download_verifica_la_copia():
    cartella = tempfile.mkdtemp()
    try:
        ctx = ctx_coda(operation="download", download_dir=cartella, verify=True)
        stato, _, _ = in_coda(ctx, contenuto=b"")         # md5 del file vuoto = MD5_OK
        assert stato == "OK", stato
        assert len(S["sessioni"]) == 1, "in download l'hash non si chiede all'apparato"
        stato, _, _ = in_coda(ctx, contenuto=b"altro")
        assert stato == "ERRORE", stato
    finally:
        shutil.rmtree(cartella, ignore_errors=True)
check("coda: in download si verifica la copia scaricata", coda_download_verifica_la_copia)


def coda_password_mai_nel_log():
    for kw in (dict(errore_connect=ft.paramiko.AuthenticationException("Authentication failed.")),
               dict(errore_upload=OSError("Connection reset by peer")),
               dict(verifica=(None, "esito della verifica non riconosciuto"))):
        stato, dettaglio, righe = in_coda(ctx_coda(verify="verifica" in kw), **kw)
        assert PASSWORD_SPIA not in "\n".join(righe + [dettaglio]), f"password nel log: {kw}"
check("coda: la password non finisce mai nel log", coda_password_mai_nel_log)

os.remove(SORGENTE_CODA)


# ---------------------------------------------------------------------------
# Lingua. Il sorgente e' scritto in italiano: ogni testo per chi usa il
# programma passa da tr(), e la sua versione inglese sta in ft.INGLESE. Qui
# si legge il sorgente stesso, cosi' una frase aggiunta senza traduzione, o
# senza tr(), si vede prima di vederla in inglese a programma aperto.
# ---------------------------------------------------------------------------
with open(TARGET, encoding="utf-8") as fh:
    ALBERO = ast.parse(fh.read())


def chiamate_tr():
    """Argomenti delle tr() del sorgente: le frasi scritte per intero, i nomi
    delle costanti tradotte in blocco (le note lunghe, nomi in maiuscolo) e
    le f-string, che non vanno. Le variabili (tr(stato)) restano fuori: il
    loro valore lo controlla chi le riempie."""
    frasi, nomi, strani = set(), set(), []
    for nodo in ast.walk(ALBERO):
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name) and nodo.func.id == "tr":
            arg = nodo.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                frasi.add(arg.value)
            elif isinstance(arg, ast.Name) and arg.id.isupper():
                nomi.add(arg.id)
            elif isinstance(arg, ast.JoinedStr):
                strani.append(nodo.lineno)
    return frasi, nomi, strani


FRASI, NOMI_TRADOTTI, TR_FSTRING = chiamate_tr()


def nodo_inglese():
    for nodo in ALBERO.body:
        if isinstance(nodo, ast.Assign) and any(getattr(t, "id", "") == "INGLESE" for t in nodo.targets):
            return nodo
    raise AssertionError("dizionario INGLESE non trovato nel sorgente")


def campi(testo):
    """Segnaposto di un testo da passare a .format()."""
    return sorted(c[1] for c in string.Formatter().parse(testo) if c[1] is not None)


def ogni_frase_tradotta():
    """Ogni tr() ha la sua traduzione, con gli stessi segnaposto: una {host}
    che sparisce in inglese perde un'informazione, una in piu' fa saltare
    .format() con un KeyError proprio quando c'e' un messaggio da dare."""
    assert not TR_FSTRING, f"tr(f\"...\") alle righe {TR_FSTRING}: la frase gia' riempita non e' nel dizionario"
    testi = FRASI | {getattr(ft, n) for n in NOMI_TRADOTTI}
    assert len(testi) > 100, f"solo {len(testi)} frasi passano da tr()"
    mancanti = sorted(t for t in testi if t not in ft.INGLESE)
    assert not mancanti, f"{len(mancanti)} senza traduzione, per esempio {mancanti[0]!r}"
    diversi = [t for t in testi if campi(t) != campi(ft.INGLESE[t])]
    assert not diversi, f"segnaposto diversi in inglese: {diversi[0]!r}"
check("lingua: ogni tr() ha la traduzione inglese", ogni_frase_tradotta)


def nessuna_traduzione_orfana():
    """Una frase cambiata nel sorgente lascia nel dizionario la traduzione di
    quella vecchia, che non serve piu' a nessuno."""
    dentro = {id(n) for n in ast.walk(nodo_inglese())}
    usate = {n.value for n in ast.walk(ALBERO)
             if id(n) not in dentro and isinstance(n, ast.Constant) and isinstance(n.value, str)}
    usate |= {getattr(ft, n) for n in NOMI_TRADOTTI}
    orfane = [t for t in ft.INGLESE if t not in usate]
    assert not orfane, f"{len(orfane)} traduzioni di frasi che non ci sono piu': {orfane[0]!r}"
check("lingua: nessuna traduzione orfana", nessuna_traduzione_orfana)


# Parole che una frase italiana contiene quasi sempre e una inglese mai.
PAROLE_ITALIANE = {
    "il", "lo", "la", "gli", "le", "di", "del", "dello", "della", "dei", "degli",
    "delle", "nel", "nella", "nei", "sul", "sulla", "sui", "al", "alla", "ai",
    "da", "dal", "dalla", "per", "con", "non", "che", "un", "una", "uno",
    "sono", "se", "questo", "questa", "nessun", "nessuna", "oppure", "anche",
    "prima", "dopo", "tutti", "solo", "e'", "gia'", "piu'", "puo'",
    "l'", "dell'", "all'", "dall'", "nell'", "sull'", "un'",
}


def frasi_italiane_fuori_da_tr():
    """Testo italiano che non passa da tr(): in inglese resterebbe italiano.

    Il riconoscimento e' grossolano - parole come "il", "di", "non" - ma una
    frase intera ne contiene quasi sempre una. Le etichette di una parola sola
    ("Salva") le controlla test-gui, che costruisce la finestra in inglese.
    Restano fuori le docstring, il selftest (parla a chi sviluppa), il
    dizionario, la firma dell'autore e i nomi dei device type, che si
    traducono dove si mostrano (tr(c["label"])). Le frasi che hanno gia' una
    traduzione non si escludono: scritte senza tr() resterebbero italiane.
    """
    esclusi = {id(n) for n in ast.walk(nodo_inglese())}
    etichette = {c["label"] for c in ft.DEVICE_COMMANDS.values()}
    for nodo in ast.walk(ALBERO):
        if isinstance(nodo, (ast.Module, ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(nodo):
            esclusi.add(id(nodo.body[0].value))
        if isinstance(nodo, ast.FunctionDef) and nodo.name == "selftest":
            esclusi |= {id(n) for n in ast.walk(nodo)}
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name) and nodo.func.id == "tr":
            esclusi |= {id(n) for n in ast.walk(nodo.args[0])}
        if isinstance(nodo, ast.Assign) and any(getattr(t, "id", "") in NOMI_TRADOTTI for t in nodo.targets):
            esclusi |= {id(n) for n in ast.walk(nodo.value)}
    trovate = []
    for nodo in ast.walk(ALBERO):
        if (id(nodo) in esclusi or not isinstance(nodo, ast.Constant) or not isinstance(nodo.value, str)
                or nodo.value in etichette or nodo.value == ft.AUTORE):
            continue
        parole = re.findall(r"[A-Za-z]+'?", nodo.value)
        if any((p.islower() or p.istitle()) and p.lower() in PAROLE_ITALIANE for p in parole):
            trovate.append(f"riga {nodo.lineno} {nodo.value[:50]!r}")
    assert not trovate, f"{len(trovate)} fuori da tr(): " + "; ".join(trovate[:6])
check("lingua: nessuna frase italiana fuori da tr()", frasi_italiane_fuori_da_tr)


def finestre_di_dialogo_tradotte():
    """Titoli e testi di messagebox, filedialog e _ask_yn passano da tr():
    anche quelli di una parola sola, che la ricerca qui sopra non vede."""
    scoperti = []
    for nodo in ast.walk(ALBERO):
        if not (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)):
            continue
        f = nodo.func
        dialogo = isinstance(f.value, ast.Name) and f.value.id in ("messagebox", "filedialog")
        if not (dialogo or f.attr == "_ask_yn"):
            continue
        for arg in nodo.args + [k.value for k in nodo.keywords]:
            if isinstance(arg, ast.JoinedStr) or (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                scoperti.append(f"riga {nodo.lineno}")
    assert not scoperti, f"testi senza tr(): {', '.join(scoperti)}"
check("lingua: finestre di dialogo tradotte", finestre_di_dialogo_tradotte)


def inglese_a_richiesta():
    """Le funzioni rispondono nella lingua del programma, decisa all'avvio, e
    tr() accetta una lingua diversa per il singolo testo."""
    vera = ft.LINGUA
    try:
        ft.LINGUA = "en"
        assert ft.friendly_error(socket.timeout()).startswith("Timeout: the device"), ft.friendly_error(socket.timeout())
        problema = ft.normalizza_hash("a" * 128, "md5")[1]
        assert problema.startswith("An md5 hash") and "sha512" in problema, problema
        ft.LINGUA = "it"
        assert ft.friendly_error(socket.timeout()).startswith("Timeout: il dispositivo")
        assert ft.tr("Pronto", "en") == "Ready"
    finally:
        ft.LINGUA = vera
check("lingua: testi in inglese a richiesta", inglese_a_richiesta)


def lingua_del_pc():
    """Windows in italiano (anche svizzero) -> italiano; qualunque altra
    lingua -> inglese. Conta la lingua di Windows, non il formato regionale."""
    kernel32 = ft.ctypes.windll.kernel32
    vera = kernel32.GetUserDefaultUILanguage
    try:
        for codice, attesa in ((0x0410, "it"), (0x0810, "it"), (0x0409, "en"),
                               (0x0809, "en"), (0x0407, "en"), (0x040C, "en")):
            kernel32.GetUserDefaultUILanguage = lambda c=codice: c
            assert ft.lingua_del_pc() == attesa, (hex(codice), ft.lingua_del_pc())
    finally:
        kernel32.GetUserDefaultUILanguage = vera
check("lingua: quella di Windows decide la partenza", lingua_del_pc)


def lingua_scelta_e_salvata():
    """La scelta fatta nella finestra si ritrova all'avvio dopo; senza scelta,
    o con un file illeggibile, decide la lingua del PC. Il file e' uno
    temporaneo: quello vero, nella cartella dell'utente, non si tocca."""
    cartella = tempfile.mkdtemp()
    veri = (ft.APP_DIR, ft.IMPOSTAZIONI_FILE)
    try:
        ft.APP_DIR = os.path.join(cartella, "non-ancora-creata")
        ft.IMPOSTAZIONI_FILE = os.path.join(ft.APP_DIR, "impostazioni.json")
        assert ft.carica_lingua() == "auto"
        assert ft.lingua_da_usare("auto") == ft.lingua_del_pc()
        for scelta in ("en", "it", "auto"):
            assert ft.salva_lingua(scelta) is True, scelta
            assert ft.carica_lingua() == scelta, scelta
        assert ft.lingua_da_usare("en") == "en" and ft.lingua_da_usare("it") == "it"
        for rotto in ("{rotto", '{"lingua": "fr"}', '["en"]', ""):
            with open(ft.IMPOSTAZIONI_FILE, "w", encoding="utf-8") as fh:
                fh.write(rotto)
            assert ft.carica_lingua() == "auto", rotto
    finally:
        ft.APP_DIR, ft.IMPOSTAZIONI_FILE = veri
        shutil.rmtree(cartella, ignore_errors=True)
check("lingua: la scelta si salva e si rilegge", lingua_scelta_e_salvata)


print()
if errors:
    print(f"TEST LOGICA FALLITO ({len(errors)}):")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print("TEST LOGICA OK")
