#!/usr/bin/env python3
"""
FileTrasf-inator GUI per dispositivi di rete via Netmiko + Paramiko + SCP.

Architettura
------------
 - Netmiko  : sessione CLI (test connessione, enable, verifica/abilitazione SCP
              server, verifica AAA, listing del filesystem, ripristino config)
 - Paramiko : trasferimento SCP puro, senza shell interattiva, un solo canale
              SSH aperto -> compatibile con device a sessione singola (es. C1000)

Le due sessioni non sono MAI aperte contemporaneamente: la sessione CLI viene
chiusa prima di aprire quella SCP e riaperta subito dopo.

Tutta la comunicazione dai thread worker verso la GUI passa da UIBridge
(coda + pump sul main thread): nessun widget Tk viene toccato fuori dal
main thread.

Dipendenze:
    pip install netmiko scp paramiko

Per la lista completa dei device_type supportati:
    https://github.com/ktbyers/netmiko/blob/develop/PLATFORMS.md

by Console di Spilamberto
"""

__version__ = "5.3.3"

import copy
import ctypes
import errno
import hashlib
import json
import locale
import os
import queue
import re
import shlex
import socket
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

import paramiko
from netmiko import ConnectHandler
from scp import SCPClient

try:  # netmiko >= 4
    from netmiko import NetmikoTimeoutException, NetmikoAuthenticationException
except ImportError:  # netmiko 3.x
    from netmiko.ssh_exception import (  # type: ignore
        NetMikoTimeoutException as NetmikoTimeoutException,
        NetMikoAuthenticationException as NetmikoAuthenticationException,
    )


# ---------------------------------------------------------------------------
# Percorsi applicativi (nella home utente: sempre scrivibile, anche se il
# programma gira da una cartella di rete o da OneDrive)
# ---------------------------------------------------------------------------
APP_DIR = os.path.join(os.path.expanduser("~"), ".filetrasf-inator")
PROFILES_FILE = os.path.join(APP_DIR, "profili.json")
IMPOSTAZIONI_FILE = os.path.join(APP_DIR, "impostazioni.json")   # lingua scelta
LOG_DIR = os.path.join(APP_DIR, "log")

# File distribuiti insieme al programma: da sorgente stanno accanto al .py,
# nell'eseguibile ci finiscono dentro (vedi resource_path).
#   GUIDA.txt   guida per chi usa il programma, mostrata dal pulsante "Info".
#               E' cosa diversa da LEGGIMI.txt, che parla del progetto (test,
#               compilazione, struttura della cartella) e non serve a chi ha
#               in mano solo l'exe.
#               In inglese la guida e' GUIDE.txt: il nome si traduce come
#               ogni altro testo, con tr(GUIDA_NAME).
#   scp.ico     icona, sia dell'eseguibile sia delle finestre.
GUIDA_NAME = "GUIDA.txt"
ICONA_NAME = "scp.ico"
NETMIKO_PLATFORMS_URL = "https://github.com/ktbyers/netmiko/blob/develop/PLATFORMS.md"


def resource_path(nome: str) -> str:
    """Percorso di un file distribuito insieme al programma.

    Da sorgente sta accanto al .py; dentro l'eseguibile PyInstaller i file
    aggiunti con --add-data vengono estratti nella cartella temporanea
    indicata da sys._MEIPASS.
    """
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, nome)


# Come si chiama il programma e di chi porta la firma
NOME_PROGRAMMA = "FileTrasf-inator"
AUTORE = "Console di Spilamberto"


def intestazione(coda: str = "") -> str:
    """Titolo per le finestre: "<nome> v<versione>" piu' quel che segue."""
    return f"{NOME_PROGRAMMA} v{__version__}{coda}"


# ---------------------------------------------------------------------------
# Lingua
#
# Il sorgente e' scritto in italiano. Ogni testo per chi usa il programma
# passa da tr(), che in inglese lo cerca nel dizionario INGLESE in fondo al
# file: test-logica pretende che ogni tr() abbia la sua traduzione. La lingua
# si decide una volta, all'avvio: quella scelta nella finestra se c'e',
# altrimenti quella di Windows. Cambiarla vale dall'avvio successivo: i
# testi si scrivono quando si costruisce la finestra.
# ---------------------------------------------------------------------------
LINGUA = "it"       # "it" o "en": la decide l'avvio, i test la cambiano a mano


def tr(testo: str, lingua: str = None) -> str:
    """Il testo nella lingua del programma, o in quella indicata."""
    if (lingua or LINGUA) == "en":
        return INGLESE.get(testo, testo)
    return testo


def lingua_del_pc() -> str:
    """"it" se Windows e' in italiano, "en" con qualunque altra lingua.

    Conta la lingua dell'interfaccia di Windows, non il formato regionale:
    chi ha Windows in inglese e le date all'italiana legge i menu in
    inglese. Fuori da Windows decide la lingua dell'ambiente.
    """
    try:
        # 0x10 e' l'italiano in tutte le sue varianti (Italia, Svizzera)
        italiano = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x10
    except AttributeError:          # ctypes.windll c'e' solo su Windows
        italiano = (locale.getlocale()[0] or "").lower().startswith("it")
    return "it" if italiano else "en"


def carica_lingua() -> str:
    """Lingua scelta nella finestra: "it", "en", oppure "auto" se non ne e'
    stata scelta una o il file non si legge, e allora decide il PC."""
    try:
        with open(IMPOSTAZIONI_FILE, encoding="utf-8") as fh:
            scelta = json.load(fh).get("lingua")
    except (OSError, ValueError, AttributeError):
        return "auto"
    return scelta if scelta in ("it", "en") else "auto"


def salva_lingua(scelta: str) -> bool:
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        with open(IMPOSTAZIONI_FILE, "w", encoding="utf-8") as fh:
            json.dump({"lingua": scelta}, fh, indent=2)
        return True
    except OSError:
        return False


def lingua_da_usare(scelta: str) -> str:
    """La lingua per una scelta della tendina: "auto" segue il PC."""
    return lingua_del_pc() if scelta == "auto" else scelta


def guida_text(lingua: str = None) -> str:
    """Contenuto della guida nella lingua del programma (o in quella
    indicata), stringa vuota se il file non e' reperibile.

    Il testo non e' duplicato nel sorgente apposta: cosi' la finestra Info
    mostra sempre lo stesso GUIDA.txt che sta nella cartella del progetto,
    senza il rischio che le due copie divergano.
    """
    try:
        with open(resource_path(tr(GUIDA_NAME, lingua)), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


# ---------------------------------------------------------------------------
# Comandi per piattaforma
#
# Solo le piattaforme di cui i comandi sono certi hanno scp_enable/scp_disable
# valorizzati: altrove il programma NON manda comandi di configurazione e si
# limita ad avvisare. Un comando di config sbagliato su un apparato in
# produzione costa piu' di una verifica saltata.
#
# Stessa regola per 'verify', il comando che fa calcolare il checksum
# all'apparato: e' di sola lettura e non cambia niente, ma se la sintassi non
# e' quella giusta l'apparato risponde "Invalid input" e l'unico risultato e'
# far credere di aver verificato. Dove non e' certa, la chiave resta None.
# ---------------------------------------------------------------------------
_CISCO_IOS = {
    "label": "Cisco IOS / IOS-XE",
    "cli": True,            # usa una sessione CLI netmiko
    "enable": True,         # richiede enable mode
    "scp_check": "show run | include ip scp server enable",
    "scp_marker": "ip scp server enable",
    "scp_enable": ["ip scp server enable"],
    "scp_disable": ["no ip scp server enable"],
    "dir": "dir {fs}",
    "delete": "delete /force {path}",
    "verify": "verify /{algo} {path} {hash}",
    "aaa": True,            # SCP richiede aaa authorization exec
    "fs_options": ["flash:", "bootflash:", "slot0:", "disk0:", "system:"],
}

DEVICE_COMMANDS = {
    "cisco_ios": _CISCO_IOS,
    "cisco_xe": dict(_CISCO_IOS, label="Cisco IOS-XE"),
    "cisco_nxos": {
        "label": "Cisco NX-OS",
        "cli": True,
        "enable": False,    # NX-OS non ha enable mode
        "scp_check": "show run | include scp-server",
        "scp_marker": "feature scp-server",
        "scp_enable": ["feature scp-server"],
        "scp_disable": ["no feature scp-server"],
        "dir": "dir {fs}",
        "delete": "delete {path} no-prompt",
        # NX-OS non ha 'verify': l'hash si chiede e si confronta qui.
        "verify": "show file {path} {algo}sum",
        "aaa": False,
        "fs_options": ["bootflash:", "volatile:", "logflash:"],
    },
    "cisco_asa": {
        "label": "Cisco ASA",
        "cli": True,
        "enable": True,
        "scp_check": "show run | include ssh scopy",
        "scp_marker": "ssh scopy enable",
        "scp_enable": ["ssh scopy enable"],
        "scp_disable": ["no ssh scopy enable"],
        "dir": "dir {fs}",
        "delete": "delete /noconfirm {path}",
        "verify": "verify /{algo} {path} {hash}",
        "aaa": False,
        "fs_options": ["disk0:", "disk1:", "flash:"],
    },
    # --- Piattaforme senza gestione automatica dell'SCP server ---------------
    # Il listing viene tentato (un comando show sbagliato e' innocuo), la
    # configurazione no.
    "huawei": {
        "label": "Huawei VRP",
        "cli": True, "enable": True,
        "scp_check": None, "scp_marker": None, "scp_enable": None, "scp_disable": None,
        "dir": "dir {fs}", "delete": None, "verify": None, "aaa": False,
        "fs_options": ["flash:", "cfcard:"],
    },
    "huawei_vrpv8": {
        "label": "Huawei VRP v8",
        "cli": True, "enable": True,
        "scp_check": None, "scp_marker": None, "scp_enable": None, "scp_disable": None,
        "dir": "dir {fs}", "delete": None, "verify": None, "aaa": False,
        "fs_options": ["flash:", "cfcard:"],
    },
    "hp_procurve": {
        "label": "HP ProCurve",
        "cli": True, "enable": True,
        "scp_check": None, "scp_marker": None, "scp_enable": None, "scp_disable": None,
        "dir": "dir", "delete": None, "verify": None, "aaa": False,
        "fs_options": ["flash:", "/"],
    },
    "hp_comware": {
        "label": "HP Comware",
        "cli": True, "enable": True,
        "scp_check": None, "scp_marker": None, "scp_enable": None, "scp_disable": None,
        "dir": "dir {fs}", "delete": None, "verify": None, "aaa": False,
        "fs_options": ["flash:/", "cf:/"],
    },
    "aruba_osswitch": {
        "label": "Aruba OS-Switch",
        "cli": True, "enable": True,
        "scp_check": None, "scp_marker": None, "scp_enable": None, "scp_disable": None,
        "dir": "dir", "delete": None, "verify": None, "aaa": False,
        "fs_options": ["flash:", "/"],
    },
    "juniper_junos": {
        "label": "Juniper Junos",
        "cli": True, "enable": False,   # Junos non ha enable mode
        "scp_check": None, "scp_marker": None, "scp_enable": None, "scp_disable": None,
        # Junos ha 'file checksum', ma con nomi di algoritmo suoi (sha-512):
        # finche' non e' verificato sul campo resta fuori, come l'SCP server.
        "dir": "file list {fs}", "delete": None, "verify": None, "aaa": False,
        "fs_options": ["/var/tmp/", "/var/home/", "/config/"],
    },
    "linux": {
        "label": "Linux",
        "cli": True, "enable": False,
        "scp_check": None, "scp_marker": None, "scp_enable": None, "scp_disable": None,
        "dir": "ls -l {fs}", "delete": "rm -f {path}",
        "verify": "{algo}sum {path}", "aaa": False,
        "fs_options": ["/tmp/", "/var/tmp/", "/home/"],
        # I comandi li legge una shell: nomi e percorsi vanno quotati, o un
        # file chiamato "x;reboot" diventerebbe un secondo comando.
        "shell": True,
    },
    # --- Modalita' generica: nessuna sessione CLI, solo SCP ------------------
    "generic": {
        "label": "Generico (solo SCP, nessun comando CLI)",
        "cli": False, "enable": False,
        "scp_check": None, "scp_marker": None, "scp_enable": None, "scp_disable": None,
        "dir": None, "delete": None, "verify": None, "aaa": False,
        "fs_options": ["flash:", "/tmp/"],
    },
}

DEVICE_TYPES = list(DEVICE_COMMANDS.keys())

AAA_AUTHZ_CMD = "aaa authorization exec default local"

MIN_BUFF_KB, MAX_BUFF_KB, DEF_BUFF_KB = 8, 8192, 128
MIN_TIMEOUT, MAX_TIMEOUT, DEF_TIMEOUT = 5, 300, 30

# Verifica del checksum: algoritmo -> lunghezza dell'hash in caratteri esa.
# La lunghezza serve due volte: per controllare l'hash che l'operatore
# incolla e per riconoscerlo dentro la risposta dell'apparato.
# md5 lo capiscono tutti; sha512 vuole IOS-XE recenti, e dove non c'e'
# l'apparato risponde "Invalid input" e il programma lo riporta invece di
# dare per buono un trasferimento che non ha controllato.
ALGORITMI_HASH = {"md5": 32, "sha512": 128}
ALGO_DEFAULT = "md5"

# 'verify' su un'immagine da qualche centinaio di MB puo' metterci minuti:
# il timeout della sessione (30s di suo) lo taglierebbe a meta'.
VERIFY_TIMEOUT = 900


# ---------------------------------------------------------------------------
# Helper puri (coperti da --selftest)
# ---------------------------------------------------------------------------
_FREE_RE = re.compile(r"([\d,\.]+)\s+bytes\s+free", re.I)
_ILLEGAL_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')
# Nomi che Windows riserva ai dispositivi, con o senza estensione: "nul.txt"
# non e' un file ma il nulla.
_NOMI_RISERVATI = {"CON", "PRN", "AUX", "NUL",
                   *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
# Righe con cui gli apparati rifiutano un comando. Si cerca il motivo del
# rifiuto e non il solo %: anche i messaggi di syslog che finiscono
# nell'output cominciano con %, e non sono errori.
_RIFIUTO_CLI = re.compile(
    r"%\s*(invalid|incomplete|ambiguous|unknown|unrecognized|error)"
    r"|^\s*(error|syntax error)\b"
    r"|authorization failed|permission denied|no such file|cannot remove",
    re.I)


def human_size(n) -> str:
    """Dimensione leggibile. None -> trattino."""
    if n is None:
        return "—"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def human_time(seconds) -> str:
    """Durata leggibile m:ss oppure h:mm:ss. None/infinito -> trattino."""
    if seconds is None:
        return "—"
    seconds = float(seconds)
    if seconds < 0 or seconds != seconds or seconds == float("inf"):
        return "—"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def safe_local_name(name: str) -> str:
    """Nome file sicuro per il filesystem locale: niente percorsi, niente
    caratteri illegali su Windows, niente '..'."""
    name = os.path.basename(name.replace("\\", "/").rstrip("/"))
    # Punti e spazi in fondo Windows li toglie da solo: il file creato avrebbe
    # un nome diverso da quello su cui si e' chiesto "lo sovrascrivo?".
    name = _ILLEGAL_CHARS.sub("_", name).strip().rstrip(". ")
    if not name:
        name = "download.bin"
    if name.split(".")[0].strip().upper() in _NOMI_RISERVATI:
        name = "_" + name
    return name


def nome_in_coda(host: str, nome: str) -> str:
    """Nome locale di un file scaricato in coda: tutti gli apparati scaricano
    nella stessa cartella, e senza l'host davanti si sovrascriverebbero."""
    return f"{safe_local_name(host)}_{nome}"


def altro_filesystem(remote_path: str, fs: str):
    """Filesystem scritto nel percorso remoto, se diverso da quello del campo
    File system: "usbflash0:img.bin" con fs "flash:/" da' "usbflash0:".
    None se e' lo stesso o se il percorso non ne nomina uno.

    Serve al controllo dello spazio, che va fatto dove il file finira'.
    """
    if ":" not in remote_path:
        return None
    dispositivo = remote_path.split(":", 1)[0] + ":"
    return None if fs.startswith(dispositivo) else dispositivo


def errore_cli(output) -> str:
    """Prima riga in cui l'apparato rifiuta il comando, "" se non ce n'e'.

    send_config_set e send_command non sollevano niente quando l'apparato
    risponde "% Invalid input": restituiscono il testo e basta. Senza questo
    controllo il log scriverebbe "✔ abilitato" su un comando mai applicato, e
    "✔ ripristinata" su una configurazione rimasta com'era.
    """
    for riga in (output or "").splitlines():
        if _RIFIUTO_CLI.search(riga):
            return riga.strip()
    return ""


def hash_locale(percorso: str, algo: str) -> str:
    """Hash di un file sul PC, letto a blocchi: un'immagine da un GB non va
    caricata tutta in memoria."""
    calcolo = hashlib.new(algo)
    with open(percorso, "rb") as fh:
        for blocco in iter(lambda: fh.read(1024 * 1024), b""):
            calcolo.update(blocco)
    return calcolo.hexdigest()


def verifica_locale(percorso, atteso, algo, log):
    """Confronta l'hash della copia scaricata con quello del vendor.

    In download il file da controllare e' quello arrivato sul PC, ed e' il
    programma a calcolarne l'hash: chiederlo all'apparato confermerebbe la
    sorgente, non la copia che si andra' a usare. Restituisce (esito,
    dettaglio) come DeviceSession.verifica.
    """
    log(tr("Verifica del checksum {algo} sulla copia scaricata...").format(algo=algo))
    calcolato = hash_locale(percorso, algo)
    if calcolato == atteso:
        log(tr("✔ Checksum {algo} verificato: la copia scaricata e' quella giusta.").format(algo=algo))
        return True, tr("checksum {algo} OK").format(algo=algo)
    log(tr("✘ Checksum {algo} NON corrispondente: la copia scaricata e' diversa.").format(algo=algo))
    log(tr("    atteso:    {hash}").format(hash=atteso))
    log(tr("    calcolato: {hash}").format(hash=calcolato))
    return False, tr("checksum {algo} non corrispondente").format(algo=algo)


def resolve_remote_path(user_input: str, remote_fs: str):
    """Costruisce (percorso_remoto, nome_file_locale) dal testo digitato.

    Accetta indifferentemente 'file.bin', 'flash:file.bin', 'flash:/dir/file.bin'
    o '/var/tmp/file.bin' senza duplicare il prefisso del filesystem.
    """
    raw = user_input.strip().strip('"').replace("\\", "/")
    if ":" in raw:                       # l'utente ha gia' indicato il filesystem
        remote, tail = raw, raw.split(":", 1)[1]
    elif raw.startswith("/"):            # percorso assoluto unix
        remote, tail = raw, raw
    else:
        remote, tail = remote_fs + raw.lstrip("/"), raw
    return remote, safe_local_name(tail)


def parse_dir_output(text: str):
    """Estrae (elenco_file, byte_liberi) dall'output di dir / ls -l.

    Riconosce il formato IOS/ASA ('<n>  -rw-  <size>  <data>  <nome>'), quello
    NX-OS ('<size>  <data>  <nome>', senza indice ne' flag) e quello di
    'ls -l'. Restituisce ([], None) se non riconosce nulla: in quel caso
    l'output grezzo resta comunque nel log.
    """
    entries = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue

        # Formato IOS/ASA: indice, flag, dimensione, data..., nome. Huawei
        # e' uguale ma separa le migliaia con la virgola.
        taglia = parts[2].replace(",", "")
        if parts[0].rstrip(".").isdigit() and parts[1][0] in "-d" and taglia.isdigit():
            if parts[1].startswith("d"):     # directory
                continue
            entries.append({"name": parts[-1], "size": int(taglia),
                            "date": " ".join(parts[3:-1])})
            continue

        # Formato NX-OS: dimensione, mese, giorno, ora, anno, nome; le
        # cartelle si riconoscono solo dalla barra in fondo al nome. Letto
        # con la regola IOS la "dimensione" sarebbe il giorno del mese.
        if (len(parts) >= 6 and parts[0].isdigit() and parts[1].isalpha()
                and parts[2].isdigit() and ":" in parts[3] and parts[4].isdigit()):
            if parts[-1].endswith("/"):
                continue
            entries.append({"name": parts[-1], "size": int(parts[0]),
                            "date": " ".join(parts[1:-1])})
            continue

        # Formato ls -l: permessi, link, user, group, dimensione, data..., nome
        if (len(parts) >= 8 and len(parts[0]) >= 10
                and parts[0][0] in "-dlbcps" and parts[4].isdigit()):
            if parts[0][0] == "d":
                continue
            entries.append({"name": parts[-1], "size": int(parts[4]),
                            "date": " ".join(parts[5:-1])})

    free = None
    m = _FREE_RE.search(text)
    if m:
        try:
            free = int(m.group(1).replace(",", "").replace(".", ""))
        except ValueError:
            free = None
    return entries, free


def normalizza_hash(testo: str, algo: str = ALGO_DEFAULT):
    """Ripulisce l'hash incollato dall'operatore e dice se puo' andare.

    Restituisce (hash, problema): `problema` e' None quando il valore va bene,
    altrimenti la frase da mostrare.

    L'hash arriva dal vendor, dalla stessa pagina da cui si e' scaricato il
    file, e passa da un copia-incolla: spazi, a capo e cifre raggruppate sono
    la norma e vanno tolti. Oltre a quello non si indovina niente — un hash
    accettato per compiacenza farebbe fallire la verifica sull'apparato senza
    che il file abbia il minimo problema, ed e' il modo migliore per far
    perdere fiducia in un controllo che invece serve.
    """
    pulito = "".join(testo.split()).lower()
    if not pulito:
        return "", tr("Incolla l'hash che il vendor pubblica accanto al file, "
                      "oppure togli la spunta della verifica.")

    fuori = sorted(set(c for c in pulito if c not in "0123456789abcdef"))
    if fuori:
        return pulito, tr("Un hash contiene solo cifre e lettere dalla A alla F. "
                          "Qui dentro c'e' anche: {caratteri}").format(caratteri=" ".join(fuori))

    lunghezza = ALGORITMI_HASH.get(algo, 32)
    if len(pulito) != lunghezza:
        problema = tr("Un hash {algo} e' lungo {lunghezza} caratteri, questo ne ha {questo}.").format(
            algo=algo, lunghezza=lunghezza, questo=len(pulito))
        for altro, lung in ALGORITMI_HASH.items():
            if altro != algo and len(pulito) == lung:
                problema += tr(" Sembra un {altro}: cambia la tendina accanto alla spunta.").format(altro=altro)
        return pulito, problema

    return pulito, None


def esito_verifica(output: str, atteso: str, algo: str = ALGO_DEFAULT, comando: str = ""):
    """Legge la risposta dell'apparato al comando di verifica.

    Restituisce (esito, calcolato): esito True se l'hash dell'apparato coincide
    con quello atteso (quello del vendor, incollato dall'operatore), False se
    non coincide, None se nella risposta non si riconosce nessun hash —
    comando non supportato, immagine vecchia, output inatteso.

    None NON e' un ok: chi chiama lo dice a chiare lettere e stampa la risposta
    grezza. Un "non lo so" spacciato per "verificato" sarebbe peggio che non
    verificare affatto, perche' toglie anche il dubbio.

    L'esito lo decide l'hash trovato nell'output, non la parola "Verified":
    cosi' lo stesso codice legge il "Verified (flash:x) = ..." di IOS, il
    "Computed signature = ..." di quando non torna, l'hash nudo di NX-OS e
    l'output di md5sum, senza una regola diversa per piattaforma.
    """
    atteso = (atteso or "").strip().lower()
    cerca = re.compile(r"\b[0-9a-fA-F]{%d}\b" % ALGORITMI_HASH.get(algo, 32))
    eco = comando.strip().lower()
    # Dove il comando contiene l'hash atteso (verify di IOS e ASA), una riga
    # senza "Verified"/"Computed" puo' essere l'eco col prompt davanti o
    # spezzata a capo dal terminale: li' un hash da solo non e' una risposta.
    serve_marcatore = bool(atteso) and atteso in eco
    calcolato = None

    for riga in output.splitlines():
        basso = riga.lower()
        # L'eco del comando contiene l'hash che gli abbiamo mandato noi:
        # prenderlo per buono vorrebbe dire confrontarlo con se stesso.
        if eco and basso.strip().startswith(eco):
            continue
        # Stesso motivo per "Submitted signature", che IOS a volte mette sulla
        # stessa riga di quello calcolato: si tiene solo la parte prima.
        if "submitted" in basso:
            taglio = basso.index("submitted")
            riga, basso = riga[:taglio], basso[:taglio]

        trovati = [h.lower() for h in cerca.findall(riga)]
        if not trovati:
            continue
        if "verified" in basso or "computed" in basso:
            calcolato = trovati[-1]      # marcatore esplicito: e' quello buono
            break
        if calcolato is None and not serve_marcatore:
            calcolato = trovati[0]       # piattaforme che stampano solo l'hash

    if calcolato is None:
        return None, None
    return calcolato == atteso, calcolato


def friendly_error(exc: Exception) -> str:
    """Traduce le eccezioni piu' comuni in un messaggio utile al tecnico."""
    s = str(exc)
    low = s.lower()

    # Errori del PC: file da caricare sparito, cartella protetta, disco pieno.
    # Letti con le regole qui sotto diventerebbero "Privilege denied" o "file
    # non trovato sul dispositivo", e il tecnico cercherebbe sull'apparato.
    if isinstance(exc, OSError) and (exc.filename or exc.errno == errno.ENOSPC):
        dove = f": {exc.filename}" if exc.filename else ""
        return tr("Errore sul PC, non sul dispositivo ({errore}){dove}").format(
            errore=exc.strerror or s, dove=dove)
    if isinstance(exc, (paramiko.AuthenticationException, NetmikoAuthenticationException)):
        return tr("Autenticazione fallita: username, password o enable password errati.")
    if isinstance(exc, (socket.timeout, NetmikoTimeoutException)) or "timed out" in low:
        return tr("Timeout: il dispositivo non risponde. Verifica indirizzo, "
                  "raggiungibilita' e che SSH sia attivo.")
    if "authentication" in low and "fail" in low:
        return tr("Autenticazione fallita: username, password o enable password errati.")
    if "refused" in low or "unable to connect to port" in low:
        return tr("Connessione rifiutata: SSH non e' in ascolto su quella porta.")
    if "unreachable" in low or "getaddrinfo" in low or "name or service not known" in low:
        return tr("Host irraggiungibile o nome non risolvibile.")
    if "pattern not detected" in low or "search pattern never detected" in low:
        return tr("Il dispositivo risponde ma il 'Device type' selezionato non sembra corretto.")
    if "privilege denied" in low or "permission denied" in low:
        return tr("Privilege denied: sul dispositivo manca 'aaa authorization exec "
                  "default local' oppure l'utente non ha privilegio 15.")
    if "no such file" in low:
        return tr("File non trovato sul dispositivo: controlla nome e filesystem.")
    if "no space left" in low or "not enough space" in low:
        return tr("Spazio insufficiente sul filesystem del dispositivo.")
    if "connection reset" in low or "closed by" in low:
        return tr("Connessione chiusa dal dispositivo: possibile limite di sessioni "
                  "SSH contemporanee o timeout della vty.")
    return s


# ---------------------------------------------------------------------------
# Ponte thread-safe verso la GUI
# ---------------------------------------------------------------------------
class UIBridge:
    """I thread worker accodano callable, il main thread li esegue.

    Sostituisce le chiamate dirette ai widget Tk dai thread di lavoro, che
    non sono thread-safe.
    """

    def __init__(self, root: tk.Tk, on_error=None):
        self.root = root
        self._q = queue.Queue()
        self._alive = True
        # Chiamata dentro l'except: puo' leggere l'eccezione in corso.
        self._on_error = on_error or traceback.print_exc

    def call(self, fn, *args):
        self._q.put((fn, args))

    def start(self):
        self._pump()

    def stop(self):
        self._alive = False

    def _pump(self):
        if not self._alive:
            return
        # Riprogrammato subito: un handler bloccante (es. un messagebox) non
        # deve fermare lo scorrimento del log.
        self.root.after(80, self._pump)
        while True:
            try:
                fn, args = self._q.get_nowait()
            except queue.Empty:
                return
            try:
                fn(*args)
            except Exception:
                self._on_error()


# ---------------------------------------------------------------------------
# Avanzamento sull'icona nella barra delle applicazioni
# ---------------------------------------------------------------------------
class _GUID(ctypes.Structure):
    """Identificativo COM. Non lo si costruisce a mano: lo riempie ole32
    partendo dalla stringa fra parentesi graffe."""
    _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16),
                ("d3", ctypes.c_uint16), ("d4", ctypes.c_ubyte * 8)]


class BarraApplicazioni:
    """Avanzamento disegnato da Windows sul pulsante nella barra applicazioni.

    Serve a chi lancia un trasferimento lungo e poi va a fare altro: con la
    finestra ridotta a icona il pulsante si colora da solo, verde mentre il
    file passa e rosso se qualcosa e' andato storto, senza doverla riaprire
    per sapere a che punto e'.

    Si passa da ITaskbarList3, che e' un oggetto COM di sistema: nessuna
    libreria in piu' da installare o da imbarcare nell'eseguibile, solo
    ctypes e le DLL che Windows ha gia'. L'oggetto viene creato alla prima
    richiesta, non all'avvio, perche' prima che la finestra sia a video il
    pulsante nella barra non esiste ancora.

    Se il sistema non e' Windows, o una qualsiasi delle chiamate fallisce,
    l'oggetto si spegne e da li' in poi ogni metodo non fa nulla: e' un di
    piu' visivo e non deve mai far fallire un trasferimento.

    Tutti i metodi vanno chiamati dal main thread (dai worker si passa da
    UIBridge, come per i widget): il puntatore COM appartiene al thread che
    lo ha creato.
    """

    _CLSID_TASKBARLIST = "{56FDF344-FD6D-11D0-958A-006097C9A090}"
    _IID_ITASKBARLIST3 = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"

    # TBPFLAG: stati previsti da Windows per la barra
    _NIENTE = 0
    _NORMALE = 0x2
    _ERRORE = 0x4
    _AVVISO = 0x8           # "in pausa" per Windows: barra gialla

    def __init__(self, root: tk.Tk):
        self.root = root
        self._spento = not sys.platform.startswith("win")
        self._obj = None            # puntatore all'interfaccia
        self._hwnd = None
        self._stato_corrente = None  # per non rimandare lo stesso stato a ogni giro

    # -- uso ---------------------------------------------------------------
    def avanzamento(self, pct: float):
        """Barra normale riempita al pct indicato (0-100)."""
        if self._pronta():
            self._imposta_stato(self._NORMALE)
            self._chiama(self._valore, ctypes.c_ulonglong(int(max(0.0, min(pct, 100.0)) * 10)),
                         ctypes.c_ulonglong(1000))

    def errore(self):
        """Barra rossa piena.

        Piena e non al punto in cui il trasferimento si e' fermato: una barra
        rossa lunga due pixel non la noterebbe nessuno, ed e' proprio il caso
        in cui l'avviso deve arrivare.
        """
        if self._pronta():
            self._imposta_stato(self._ERRORE)
            self._chiama(self._valore, ctypes.c_ulonglong(1000), ctypes.c_ulonglong(1000))

    def avviso(self):
        """Barra gialla piena: finito, ma c'e' qualcosa da controllare (un
        checksum non verificato, un ripristino non riuscito)."""
        if self._pronta():
            self._imposta_stato(self._AVVISO)
            self._chiama(self._valore, ctypes.c_ulonglong(1000), ctypes.c_ulonglong(1000))

    def spegni(self):
        """Nessuna barra: il pulsante torna com'era."""
        if self._pronta():
            self._imposta_stato(self._NIENTE)

    def chiudi(self):
        """Rilascia l'oggetto COM. Da chiamare alla chiusura del programma."""
        if self._obj is not None:
            try:
                self.spegni()
                self._rilascia(self._obj)
            except Exception:
                pass
            self._obj = None
        self._spento = True

    # -- meccanica ---------------------------------------------------------
    def _pronta(self) -> bool:
        if self._spento:
            return False
        if self._obj is None and not self._crea():
            self._spento = True
            return False
        return True

    def _crea(self) -> bool:
        try:
            # La finestra si cerca per prima: se non c'e' non vale la pena di
            # creare un oggetto COM che poi andrebbe rilasciato.
            hwnd = ctypes.c_void_p(self._finestra())

            ole32 = ctypes.windll.ole32
            ole32.CoInitialize(None)

            clsid, iid = _GUID(), _GUID()
            if ole32.CLSIDFromString(ctypes.c_wchar_p(self._CLSID_TASKBARLIST), ctypes.byref(clsid)):
                return False
            if ole32.IIDFromString(ctypes.c_wchar_p(self._IID_ITASKBARLIST3), ctypes.byref(iid)):
                return False

            obj = ctypes.c_void_p()
            # 1 = CLSCTX_INPROC_SERVER
            if ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(obj)):
                return False
            if not obj.value:
                return False

            # I metodi COM si raggiungono per posizione nella tabella virtuale.
            # L'ordine e' quello delle interfacce ereditate: IUnknown (0-2),
            # ITaskbarList (3-7), ITaskbarList2 (8), ITaskbarList3 (dal 9).
            tabella = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

            def metodo(indice, *tipi):
                return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *tipi)(tabella[indice])

            self._rilascia = metodo(2)                                   # IUnknown::Release
            hr_init = metodo(3)                                          # ITaskbarList::HrInit
            self._valore = metodo(9, ctypes.c_void_p,
                                  ctypes.c_ulonglong, ctypes.c_ulonglong)  # SetProgressValue
            self._stato = metodo(10, ctypes.c_void_p, ctypes.c_int)      # SetProgressState

            if hr_init(obj):
                self._rilascia(obj)
                return False

            self._hwnd = hwnd
            self._obj = obj
            return True
        except Exception:
            return False

    def _finestra(self) -> int:
        """Handle della finestra a cui appartiene il pulsante nella barra.

        Tk ne usa due sovrapposte: winfo_id() restituisce quella interna, che
        nella barra delle applicazioni non compare. Il pulsante e' della
        finestra radice, e GetAncestor e' il modo di risalirci.

        I tipi vanno dichiarati: senza, ctypes tratterebbe l'handle come un
        intero a 32 bit e su Windows a 64 bit un handle grande verrebbe
        troncato, indicando una finestra che non c'entra nulla.
        """
        interna = self.root.winfo_id()
        GetAncestor = ctypes.windll.user32.GetAncestor
        GetAncestor.argtypes = (ctypes.c_void_p, ctypes.c_uint)
        GetAncestor.restype = ctypes.c_void_p
        radice = GetAncestor(ctypes.c_void_p(interna), 2)       # 2 = GA_ROOT
        return radice or interna

    def _imposta_stato(self, stato: int):
        if stato != self._stato_corrente:
            if self._chiama(self._stato, ctypes.c_int(stato)):
                self._stato_corrente = stato

    def _chiama(self, funzione, *args) -> bool:
        """Invoca un metodo COM ingoiando gli errori: un avanzamento non
        disegnato non e' un buon motivo per interrompere un trasferimento."""
        try:
            return funzione(self._obj, self._hwnd, *args) == 0
        except Exception:
            self._spento = True
            return False


# ---------------------------------------------------------------------------
# Nota a comparsa
# ---------------------------------------------------------------------------
class Tooltip:
    """Riquadro esplicativo che compare passando il mouse su un widget.

    Il carattere e' monospaziato perche' le note contengono esempi di file,
    che devono restare incolonnati.
    """

    def __init__(self, widget, testo: str, ritardo: int = 400):
        self.widget = widget
        self.testo = testo
        self.ritardo = ritardo
        self._dopo = None
        self._win = None
        # add="+" per non sovrascrivere eventuali binding gia' presenti
        widget.bind("<Enter>", self._programma, add="+")
        widget.bind("<Leave>", self.nascondi, add="+")
        widget.bind("<ButtonPress>", self.nascondi, add="+")
        widget.bind("<Destroy>", self.nascondi, add="+")

    def _programma(self, _event=None):
        self._annulla()
        self._dopo = self.widget.after(self.ritardo, self.mostra)

    def _annulla(self):
        if self._dopo is not None:
            try:
                self.widget.after_cancel(self._dopo)
            except tk.TclError:
                pass
            self._dopo = None

    def mostra(self, _event=None):
        if self._win is not None:
            return
        try:
            x = self.widget.winfo_rootx() + 12
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        except tk.TclError:      # widget gia' distrutto
            return
        self._win = tk.Toplevel(self.widget)
        self._win.wm_overrideredirect(True)      # niente barra del titolo
        self._win.wm_geometry(f"+{x}+{y}")
        tk.Label(self._win, text=self.testo, justify="left", anchor="w",
                 background="#ffffe0", foreground="black",
                 relief="solid", borderwidth=1, font=("Consolas", 9),
                 padx=8, pady=6).pack()

    def nascondi(self, _event=None):
        self._annulla()
        if self._win is not None:
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None


TOOLTIP_IMPORTA_HOST = """Formato del file: testo semplice, un host per riga.

    # le righe che iniziano con # sono commenti
    10.0.0.1
    10.0.0.2
    sw-core-01.azienda.local

Righe vuote e host ripetuti vengono ignorati.
La riga viene presa intera: niente colonne separate da virgola.
Nel file NON vanno utente e password: valgono quelli dei campi qui sopra.
Il contenuto importato si aggiunge a quello gia' presente, non lo sostituisce."""


TOOLTIP_HASH = """L'hash pubblicato dal vendor accanto al file, sulla pagina da cui
l'hai scaricato. Si incolla qui tale e quale: spazi e a capo
vengono tolti da soli.

In upload, a trasferimento finito, il programma lo passa all'apparato
con 'verify /<algoritmo>', e l'apparato dice se il file che ha a
bordo ha davvero quell'hash. In download l'hash lo calcola il
programma sulla copia salvata sul PC.

L'algoritmo nella tendina deve essere quello dell'hash incollato:
md5 sono 32 caratteri, sha512 sono 128."""


DEVICE_TYPE_INFO = """DEVICE TYPE
===========

Dice a netmiko come parlare con l'apparato: che prompt aspettarsi, come
entrare in enable, con che comandi elencare i file. Non riguarda il
trasferimento SCP in se', che e' identico su tutte le piattaforme.


COSA C'E' NELLA TENDINA
-------------------------

  cisco_ios, cisco_xe, cisco_nxos, cisco_asa
      verifica e abilitazione automatica del server SCP, elenco dei file,
      ripristino della configurazione. Su cisco_ios e cisco_xe anche il
      controllo della AAA authorization.

  huawei, huawei_vrpv8, hp_procurve, hp_comware, aruba_osswitch,
  juniper_junos, linux
      elenco dei file e trasferimento, NESSUN comando di configurazione:
      il server SCP deve essere gia' attivo. E' una scelta voluta: mandare
      a un apparato in produzione un comando non verificato costa piu' di
      una verifica saltata.

  generic
      nessun comando CLI, solo il trasferimento SCP.


LISTA COMPLETA DEI DEVICE TYPE
--------------------------------

La tendina elenca solo le piattaforme provate con questo programma.
netmiko ne supporta molte altre: per la lista completa vai su

    {url}

Il campo e' scrivibile, quindi si puo' inserire a mano un device type preso
da quella lista. Attenzione pero': un device type che non compare nella
tendina viene trattato come "generic", cioe' solo trasferimento SCP, senza
comandi CLI e senza elenco dei file.
""".format(url=NETMIKO_PLATFORMS_URL)


BUFFER_INFO = """OTTIMIZZAZIONE VELOCITA' SCP
============================

Il campo "Buffer SCP (KB)" controlla quanti dati il client invia per ogni
operazione. Il valore deve essere uguale o inferiore alla window SSH/TCP
configurata sullo switch, altrimenti non ha effetto.


CHE VALORE METTERE NEL CAMPO BUFFER
-------------------------------------

  Config sullo switch                       -> Buffer da impostare
  -----------------------------------------------------------------
  Nessuna modifica (default di fabbrica)    -> 128
  ip tcp window-size 65535                  ->  64
  ip ssh window-size 65535                  ->  64
    + ip tcp window-size 65535
  ip ssh bulk-mode 131072                   -> 128
  ip ssh bulk-mode 262144                   -> 256
  ip ssh bulk-mode 524288                   -> 512

  Regola: buffer <= window dello switch.
  Nel dubbio 128 va bene per la maggior parte dei casi.


COME OTTIMIZZARE LATO SWITCH
------------------------------

1) IOS-XE 17.2.1 e superiori (C9200, C9300, ecc.)
   Singolo comando, il piu' efficace:

   switch(config)# ip ssh bulk-mode 131072

   Valori: 131072 - 1073741824 (128 KB - 1 GB)
   Da IOS-XE 17.10.1 e' abilitato di default a 128 KB.

2) IOS-XE 16.6.1 - 17.2.0 e IOS classic 15.x
   Due comandi accoppiati (devono corrispondere):

   switch(config)# ip ssh window-size 65535
   switch(config)# ip tcp window-size 65535

   Default: ~4128 bytes. Portarli a 65535 migliora sensibilmente.


COME VERIFICARE LA CONFIG ATTUALE
-----------------------------------

   switch# show run all | include tcp window
   switch# show run all | include ssh window
   switch# show run all | include ssh bulk


NOTA SULLA AAA AUTHORIZATION
------------------------------
SCP richiede che sullo switch sia configurato:

   aaa new-model
   aaa authentication login default local
   aaa authorization exec default local
   username <utente> privilege 15 secret <password>

Senza "aaa authorization exec default local" SCP dara' errore
"Privilege denied".

Il programma verifica e offre di configurare automaticamente
"aaa authorization exec default local" durante il test.
"""


# ---------------------------------------------------------------------------
# Logging: a video (via bridge) e su file
# ---------------------------------------------------------------------------
class Logger:
    def __init__(self):
        self._lock = threading.Lock()
        self._sink = None          # callable(str) verso la GUI
        self.path = None
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            self.path = os.path.join(LOG_DIR, f"filetrasf-inator-{datetime.now():%Y%m%d}.log")
        except OSError:
            self.path = None       # log su file non disponibile: si prosegue

    def set_sink(self, sink):
        self._sink = sink

    def log(self, message: str, host: str = ""):
        adesso = datetime.now()     # un orologio solo: a video e su file la stessa ora
        tag = f" [{host}]" if host else ""
        if self._sink:
            self._sink(f"[{adesso:%H:%M:%S}]{tag} {message}\n")
        self._write_file(f"{adesso:%Y-%m-%d %H:%M:%S}{tag} {message}\n")

    def solo_su_file(self, message: str):
        """Riga che va nel file e non a video."""
        self._write_file(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")

    def _write_file(self, line: str):
        if not self.path:
            return
        with self._lock:
            try:
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(line)
            except OSError as e:
                self.path = None   # disco pieno o percorso non scrivibile
                # Lo si dice una volta, a video: il file e' proprio quello che
                # si e' smesso di scrivere, e il log su file e' la traccia di
                # cosa il programma ha fatto agli apparati.
                if self._sink:
                    self._sink(f"[{datetime.now():%H:%M:%S}] "
                               + tr("⚠ Log su file interrotto ({errore}): da qui in poi le "
                                    "righe restano solo nella finestra.").format(errore=e) + "\n")


# ---------------------------------------------------------------------------
# Fotografia dei parametri della GUI
# ---------------------------------------------------------------------------
class Ctx:
    """Copia dei parametri della GUI, scattata sul main thread.

    I thread worker lavorano solo su questa copia: anche *leggere* una
    StringVar con .get() passa dall'interprete Tcl, che non e' thread-safe.
    In piu' congela i parametri all'avvio dell'operazione, cosi' una modifica
    fatta a meta' trasferimento non cambia le carte in tavola.
    """

    def __init__(self, app, host=None):
        self.host = (app.host.get() if host is None else host).strip()
        self.username = app.username.get()
        self.password = app.password.get()
        self.secret = app.enable_pw.get() or app.password.get()
        self.device_type = app.device_type.get()
        self.cmds = DEVICE_COMMANDS.get(self.device_type, DEVICE_COMMANDS["generic"])
        self.fs = app.remote_fs.get().strip().rstrip("/") + "/"
        self.buff = app.buff_bytes()
        self.timeout = app.timeout_val()
        self.restore = app.restore_after.get()
        self.leggi_verifica(app)
        # Campi dell'operazione, riempiti dal chiamante sul main thread
        self.operation = "upload"
        self.upload_file = ""
        self.upload_as = ""
        self.download_name = ""
        self.download_dir = ""
        self.auto_scp = False
        self.auto_aaa = False
        self.continue_on_error = True
        self.hosts = []

    def leggi_verifica(self, app):
        """Spunta, algoritmo e hash della verifica, letti dalla finestra.

        Sono gli stessi per le due schede: il file che si carica e' uno, e
        l'hash che il vendor gli ha messo accanto pure, che lo si mandi a un
        apparato o a venti. Si rileggono anche all'Avvia (vedi
        App._ctx_trasferimento): la spunta, di solito, si mette dopo il test.
        """
        self.verify = app.verify_checksum.get()
        self.verify_algo = app.verify_algo.get()
        self.verify_hash = normalizza_hash(app.verify_hash.get(), self.verify_algo)[0]

    def with_host(self, host: str) -> "Ctx":
        clone = copy.copy(self)
        clone.host = host.strip()
        return clone

    def netmiko_params(self) -> dict:
        return {
            "device_type": self.device_type,
            "host": self.host,
            "username": self.username,
            "password": self.password,
            "secret": self.secret,
            "fast_cli": False,
            "timeout": self.timeout,
            # netmiko 4 apre la TCP con conn_timeout (10 s di suo), non con
            # timeout: senza, il campo Timeout non varrebbe per la CLI.
            "conn_timeout": self.timeout,
        }


# ---------------------------------------------------------------------------
# Sessione CLI (netmiko)
# ---------------------------------------------------------------------------
class DeviceSession:
    """Sessione CLI su un dispositivo. Mai aperta durante il trasferimento SCP.

    `decide(title, message) -> bool` e' la funzione che risponde alle domande
    del tipo "abilito SCP?": in modalita' singola apre un dialogo, in modalita'
    multi-dispositivo restituisce il valore di una checkbox.
    """

    def __init__(self, ctx: Ctx, log, decide):
        self.ctx = ctx
        self.cmds = ctx.cmds
        self.log = log
        self.decide = decide
        self.conn = None

    # -- ciclo di vita ----------------------------------------------------
    def connect(self):
        self.conn = ConnectHandler(**self.ctx.netmiko_params())
        if self.cmds["enable"]:
            try:
                self.conn.enable()
            except Exception:
                # Enable password sbagliata: la SSH e' aperta e va chiusa
                # qui, perche' chi chiama non riceve l'oggetto e non
                # potrebbe farlo. Sugli apparati a sessione singola
                # resterebbe occupata l'unica vty fino al suo timeout.
                self.close()
                raise
        self.log(tr("✔ Connessione SSH OK, enable mode OK.") if self.cmds["enable"]
                 else tr("✔ Connessione SSH OK."))

    def close(self):
        if self.conn:
            try:
                self.conn.disconnect()
            except Exception:
                pass
            self.conn = None

    # -- SCP server -------------------------------------------------------
    def ensure_scp(self):
        """Verifica il server SCP. Restituisce i comandi applicati (da annullare)."""
        c = self.cmds
        if not c["scp_check"]:
            self.log(tr("• Verifica SCP server non disponibile su questa piattaforma: "
                        "assicurati che sia attivo."))
            return []

        out = self.conn.send_command(c["scp_check"])
        marker = c["scp_marker"]
        active = any(line.strip() == marker for line in out.splitlines())
        if active:
            self.log(tr("✔ SCP server attivo."))
            return []

        self.log(tr("⚠ SCP server NON attivo."))
        if not c["scp_enable"]:
            self.log(tr("  Abilitazione automatica non supportata: configuralo a mano."))
            return []

        # Il titolo non si traduce: in coda e' lui a dire quale spunta risponde.
        if self.decide("SCP Server",
                       tr("Il server SCP non e' attivo sul dispositivo.\nVuoi abilitarlo ora?")):
            rifiuto = errore_cli(self.conn.send_config_set(c["scp_enable"]))
            if rifiuto:
                # Niente da ripristinare: a bordo non e' cambiato niente.
                self.log(tr("✘ L'apparato ha rifiutato l'abilitazione dell'SCP server: {rifiuto}").format(
                    rifiuto=rifiuto))
                return []
            self.log(tr("✔ SCP server abilitato ({comandi}).").format(comandi=", ".join(c["scp_enable"])))
            return list(c["scp_enable"])

        self.log(tr("SCP server non abilitato: i trasferimenti probabilmente falliranno."))
        return []

    # -- AAA --------------------------------------------------------------
    def ensure_aaa(self):
        """Verifica AAA authorization exec (necessaria per SCP su Cisco IOS).

        Non configura mai 'aaa new-model': abilitarlo da remoto senza
        authentication gia' pronta chiude fuori dall'apparato.
        """
        if not self.cmds["aaa"]:
            return []

        out = self.conn.send_command("show run | include aaa")
        # Riga intera: con la AAA spenta IOS mostra "no aaa new-model".
        has_newmodel = any(riga.strip() == "aaa new-model" for riga in out.splitlines())
        has_authz = "aaa authorization exec" in out

        if not has_newmodel:
            self.log(tr("⚠ 'aaa new-model' non configurato: SCP potrebbe dare 'Privilege denied'."))
            self.log(tr("  Da configurare a mano sull'apparato:"))
            self.log("    aaa new-model")
            self.log("    aaa authentication login default local")
            self.log(f"    {AAA_AUTHZ_CMD}")
            return []

        if has_authz:
            self.log("✔ AAA authorization OK.")
            return []

        self.log(tr("⚠ 'aaa authorization exec' non configurato: necessario per SCP."))
        if self.decide("AAA Authorization",
                       tr("SCP richiede '{comando}' per funzionare.\n\n"
                          "Vuoi applicarla ora?\n"
                          "(Verra' rimossa alla disconnessione, se il ripristino e' attivo)").format(
                           comando=AAA_AUTHZ_CMD)):
            rifiuto = errore_cli(self.conn.send_config_set([AAA_AUTHZ_CMD]))
            if rifiuto:
                self.log(tr("✘ L'apparato ha rifiutato '{comando}': {rifiuto}").format(
                    comando=AAA_AUTHZ_CMD, rifiuto=rifiuto))
                return []
            self.log(tr("✔ AAA authorization configurata."))
            return [AAA_AUTHZ_CMD]

        self.log(tr("AAA non configurata: SCP potrebbe dare 'Privilege denied'."))
        return []

    # -- filesystem -------------------------------------------------------
    def _arg(self, valore: str) -> str:
        """Nome o percorso da mettere in un comando. Dove il comando lo legge
        una shell (Linux) va quotato: un file chiamato "x;reboot", preso
        dall'elenco dei file, diventerebbe un secondo comando."""
        return shlex.quote(valore) if self.cmds.get("shell") else valore

    def listing(self, fs=None):
        """Restituisce (output_grezzo, elenco_file, byte_liberi) del
        filesystem indicato, di quello della sessione se non se ne indica uno."""
        if not self.cmds["dir"]:
            return "", [], None
        out = self.conn.send_command(self.cmds["dir"].format(fs=self._arg(fs or self.ctx.fs)))
        entries, free = parse_dir_output(out)
        return out, entries, free

    def delete(self, remote_path):
        """Cancella un file sul dispositivo. False se non supportato o fallito."""
        tmpl = self.cmds["delete"]
        if not tmpl:
            self.log(tr("• Rimozione automatica non supportata su questa piattaforma."))
            return False
        try:
            rifiuto = errore_cli(self.conn.send_command_timing(tmpl.format(path=self._arg(remote_path))))
        except Exception as e:
            self.log(tr("⚠ Rimozione fallita: {errore}").format(errore=friendly_error(e)))
            return False
        if rifiuto:
            self.log(tr("⚠ Rimozione fallita, l'apparato risponde: {rifiuto}").format(rifiuto=rifiuto))
            return False
        self.log(tr("✔ Rimosso dal dispositivo: {percorso}").format(percorso=remote_path))
        return True

    # -- verifica del checksum --------------------------------------------
    def verifica(self, remote_path, atteso, algo):
        """Fa calcolare l'hash all'apparato e lo confronta con quello atteso.

        `atteso` e' l'hash che il vendor pubblica accanto al file e che
        l'operatore ha incollato nella finestra: il conto sul file vero lo fa
        l'apparato, su quello che ha effettivamente a bordo.

        E' l'unico controllo che dice davvero se il file e' quello giusto:
        SCP segnala gli errori di trasporto, ma un'immagine troncata da una
        flash piena, scritta male o semplicemente sbagliata di partenza arriva
        a fine trasferimento senza che nessuno protesti, e si scopre al reload.

        Restituisce (esito, dettaglio) con esito True/False/None; il dettaglio
        e' la frase che finisce nel Riepilogo della coda.
        """
        if not atteso:
            self.log(tr("• Verifica del checksum saltata: nessun hash da confrontare."))
            return None, tr("nessun hash da confrontare")

        tmpl = self.cmds["verify"]
        if not tmpl:
            self.log(tr("• Verifica del checksum non disponibile su questa piattaforma: "
                        "il comando va dato a mano ({algo} atteso: {hash}).").format(algo=algo, hash=atteso))
            return None, tr("checksum non verificabile su questa piattaforma")

        comando = tmpl.format(path=self._arg(remote_path), algo=algo, hash=atteso)
        self.log(tr("Verifica del checksum sull'apparato: {comando}").format(comando=comando))
        self.log(tr("  Su file grandi puo' volerci qualche minuto."))
        out = self._manda_lento(comando)
        esito, calcolato = esito_verifica(out, atteso, algo, comando)

        if esito is True:
            self.log(tr("✔ Checksum {algo} verificato: il file a bordo e' quello giusto.").format(algo=algo))
            return True, tr("checksum {algo} OK").format(algo=algo)
        if esito is False:
            self.log(tr("✘ Checksum {algo} NON corrispondente: il file a bordo e' diverso.").format(algo=algo))
            self.log(tr("    atteso:        {hash}").format(hash=atteso))
            self.log(tr("    sull'apparato: {hash}").format(hash=calcolato))
            return False, tr("checksum {algo} non corrispondente").format(algo=algo)

        self.log(tr("⚠ Esito della verifica non riconosciuto: il checksum resta da controllare. "
                    "Risposta dell'apparato:"))
        for riga in out.strip().splitlines()[:10]:
            self.log(f"    {riga}")
        return None, tr("esito della verifica non riconosciuto")

    def _manda_lento(self, comando):
        """Comando che puo' metterci minuti, come 'verify' su un'immagine IOS.

        read_timeout esiste da netmiko 4; sulla 3.x la stessa attesa si ottiene
        con delay_factor. Stessa doppia strada degli import in cima al file:
        il programma gira con tutte e due le versioni.
        """
        try:
            return self.conn.send_command(comando, read_timeout=VERIFY_TIMEOUT)
        except TypeError:
            return self.conn.send_command(comando, delay_factor=8)


def comandi_ripristino(ctx: "Ctx", applied, log=None):
    """Comandi per annullare quello che il programma ha scritto sull'apparato.

    Uno solo per tutte e due le modalita'. Erano due calcoli separati, scritti
    in momenti diversi, e avevano gia' preso strade diverse sulla AAA: in coda
    la spunta di ripristino la governava, sul singolo dispositivo veniva tolta
    comunque. Stessa etichetta, due comportamenti.

    La spunta governa TUTTO quello che abbiamo applicato, AAA compresa: chi la
    toglie sta dicendo di non toccare la configurazione, e non e' il programma
    a dover decidere quale delle sue righe e' meno importante delle altre.

    `ctx` e' quello con cui la sessione e' stata aperta, non lo stato attuale
    della GUI: se nel frattempo e' cambiato il device type, i comandi da
    mandare restano quelli della piattaforma su cui abbiamo scritto davvero.
    """
    if not applied or ctx is None:
        return []
    if not ctx.restore:
        if log:
            log(tr("• Ripristino disattivato: sull'apparato resta quello che e' stato "
                   "applicato ({comandi}).").format(comandi=", ".join(applied)))
        return []

    cmds = []
    if any(a in (ctx.cmds["scp_enable"] or []) for a in applied):
        cmds += list(ctx.cmds["scp_disable"] or [])
    cmds += [f"no {a}" for a in applied if a == AAA_AUTHZ_CMD]
    return cmds


def restore_config(ctx: "Ctx", commands, log, attempts=3, delay=4):
    """Riapre una sessione CLI e annulla le modifiche fatte dal programma.

    Con retry: dopo un trasferimento SCP la vty puo' non essere ancora libera
    sugli apparati a sessione singola.
    """
    if not commands:
        return True
    for attempt in range(1, attempts + 1):
        conn = None
        try:
            conn = ConnectHandler(**ctx.netmiko_params())
            if ctx.cmds["enable"]:
                conn.enable()
            rifiuto = errore_cli(conn.send_config_set(commands))
            if rifiuto:
                # Rifiutato una volta, lo sarebbe anche al tentativo dopo:
                # riprovare farebbe solo perdere tempo.
                log(tr("✘ Ripristino rifiutato dall'apparato: {rifiuto}").format(rifiuto=rifiuto))
                log(tr("  ATTENZIONE: controlla sul dispositivo, potrebbero restare attive: "
                       "{comandi}").format(comandi=", ".join(commands)))
                return False
            log(tr("✔ Configurazione ripristinata: {comandi}").format(comandi=", ".join(commands)))
            return True
        except Exception as e:
            if attempt < attempts:
                log(tr("⚠ Ripristino non riuscito (tentativo {tentativo}/{tentativi}), "
                       "riprovo tra {attesa}s...").format(tentativo=attempt, tentativi=attempts, attesa=delay))
                time.sleep(delay)
            else:
                log(tr("✘ Ripristino fallito dopo {tentativi} tentativi: {errore}").format(
                    tentativi=attempts, errore=friendly_error(e)))
                log(tr("  ATTENZIONE: sul dispositivo restano attive: {comandi}").format(
                    comandi=", ".join(commands)))
        finally:
            # Anche a tentativo fallito la SSH va chiusa: un enable rifiutato
            # o un comando non accettato la lascerebbero aperta, e il
            # tentativo dopo la troverebbe a occupare la vty.
            if conn:
                try:
                    conn.disconnect()
                except Exception:
                    pass
    return False


# ---------------------------------------------------------------------------
# Trasferimento SCP (paramiko puro)
# ---------------------------------------------------------------------------
class TransferWorker:
    """Trasferimento SCP senza shell interattiva: un solo canale SSH aperto."""

    def __init__(self, host, username, password, buff_size, timeout, log, on_progress):
        self.host = host
        self.username = username
        self.password = password
        self.buff_size = buff_size
        self.timeout = timeout
        self.log = log
        self.on_progress = on_progress
        self.ssh = None
        self._cancelled = False
        self._last_ui = 0.0
        self._start = 0.0
        self._complete = False     # tutti i byte sono passati sul transport
        self._size = 0             # dimensione annunciata dal protocollo scp
        # Upload chiuso dall'apparato prima della sua conferma finale: i byte
        # sono passati, ma che li abbia scritti non lo ha detto nessuno.
        self.senza_conferma = False
        # L'apparato ha accettato il file: da qui in poi un upload interrotto
        # lascia a bordo un file incompleto. Se il rifiuto arriva prima (per
        # esempio "Privilege denied" quando manca la AAA) a bordo non e'
        # cambiato niente, e un file con quel nome che c'era gia' e' intatto.
        self.file_accettato = False

    # -- progresso --------------------------------------------------------
    def _progress(self, filename, size, sent):
        # scp la chiama la prima volta appena l'apparato ha confermato
        # l'intestazione del file, prima di mandare i dati.
        self.file_accettato = True
        if self._cancelled:
            raise InterruptedError(tr("Trasferimento annullato dall'utente"))

        self._size = size
        if size and sent >= size:
            self._complete = True

        now = time.time()
        if sent < size and (now - self._last_ui) < 0.3:
            return
        self._last_ui = now

        if isinstance(filename, bytes):
            filename = filename.decode(errors="replace")

        elapsed = max(now - self._start, 1e-6)
        rate = sent / elapsed
        pct = (sent / size * 100) if size else 0.0
        eta = (size - sent) / rate if rate > 0 and size else None

        self.on_progress(pct, tr(
            "{file} — {inviati} / {totale} ({pct:.1f}%) — {velocita}/s — {tempo} rimanenti").format(
                file=os.path.basename(filename), inviati=human_size(sent), totale=human_size(size),
                pct=pct, velocita=human_size(rate), tempo=human_time(eta)))

    def cancel(self):
        self._cancelled = True

    # -- connessione ------------------------------------------------------
    def connect(self):
        self.log(tr("Connessione SCP a {host}...").format(host=self.host))
        self.ssh = paramiko.SSHClient()
        self.ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        self.ssh.connect(
            hostname=self.host,
            username=self.username,
            password=self.password,
            timeout=self.timeout,
            allow_agent=False,
            look_for_keys=False,
        )
        transport = self.ssh.get_transport()
        if transport:
            # Evita che un link instabile lasci il trasferimento appeso.
            transport.set_keepalive(30)
        self.log(tr("✔ Canale SCP aperto. Buffer: {kb} KB").format(kb=self.buff_size // 1024))

    def _scp(self):
        return SCPClient(
            self.ssh.get_transport(),
            progress=self._progress,
            socket_timeout=max(120, self.timeout * 4),
            buff_size=self.buff_size,
        )

    # -- operazioni -------------------------------------------------------
    def _tolerate_late_eof(self, exc) -> bool:
        """Alcuni apparati chiudono la sessione appena scritto l'ultimo byte:
        SCPClient.close() alza allora EOFError su un trasferimento riuscito.
        Lo si accetta solo se tutti i byte erano gia' passati."""
        if not self._complete:
            return False
        self.log(tr("⚠ Il dispositivo ha chiuso la sessione a fine trasferimento "
                    "({errore}): i dati risultano trasferiti per intero.").format(errore=type(exc).__name__))
        return True

    def upload(self, local_path, remote_path):
        size = os.path.getsize(local_path)
        self.log(f"Upload: {os.path.basename(local_path)} ({human_size(size)}) → {remote_path}")
        self._start = time.time()
        try:
            with self._scp() as scp:
                scp.put(local_path, remote_path=remote_path)
        except (EOFError, paramiko.SSHException) as e:
            if not self._tolerate_late_eof(e):
                raise
            # La chiusura puo' essere arrivata prima della conferma finale
            # dell'apparato: chi chiama lo deve sapere.
            self.senza_conferma = True
            self.log(tr("  Manca la conferma finale dell'apparato: per esserne certi "
                        "serve la verifica del checksum."))
        elapsed = time.time() - self._start
        nota = tr(" (senza conferma finale dell'apparato)") if self.senza_conferma else ""
        self.log(tr("✔ Upload completato{nota}: {percorso} in {tempo} ({velocita}/s)").format(
            nota=nota, percorso=remote_path, tempo=human_time(elapsed),
            velocita=human_size(size / max(elapsed, 1e-6))))

    def download(self, remote_path, local_path):
        """Scarica in un .part accanto alla destinazione e lo rinomina solo a
        download riuscito: se qualcosa va storto, un file che c'era gia' con
        quel nome resta com'era invece di sparire insieme al parziale."""
        parziale = local_path + ".part"
        self.log(f"Download: {remote_path} → {local_path}")
        self._start = time.time()
        try:
            with self._scp() as scp:
                scp.get(remote_path, local_path=parziale)
        except (EOFError, paramiko.SSHException) as e:
            # In download il controllo e' piu' stretto: il file locale deve
            # avere esattamente la dimensione annunciata dal dispositivo.
            complete = (os.path.exists(parziale)
                        and self._size
                        and os.path.getsize(parziale) == self._size)
            if not (complete and self._tolerate_late_eof(e)):
                self._remove_partial(parziale)
                raise
        except BaseException:
            # Un file troncato e' peggio di nessun file: lo rimuoviamo.
            self._remove_partial(parziale)
            raise

        # Un file vuoto sull'apparato e' un file come un altro: conta solo che
        # il protocollo sia arrivato in fondo e che il file ci sia.
        if not os.path.exists(parziale):
            raise IOError(tr("Il file scaricato risulta assente."))
        try:
            os.replace(parziale, local_path)
        except OSError:
            self._remove_partial(parziale)
            raise

        size = os.path.getsize(local_path)
        elapsed = time.time() - self._start
        self.log(tr("✔ Download completato: {percorso} ({dimensione}) in {tempo} ({velocita}/s)").format(
            percorso=local_path, dimensione=human_size(size), tempo=human_time(elapsed),
            velocita=human_size(size / max(elapsed, 1e-6))))

    def _remove_partial(self, local_path):
        if os.path.exists(local_path):
            try:
                os.remove(local_path)
                self.log(tr("• File locale parziale rimosso."))
            except OSError:
                self.log(tr("⚠ File locale parziale non rimosso: {percorso}").format(percorso=local_path))

    def disconnect(self):
        if self.ssh:
            try:
                self.ssh.close()
            except Exception:
                pass
            self.ssh = None


# ---------------------------------------------------------------------------
# Profili di connessione (senza password)
# ---------------------------------------------------------------------------
def load_profiles() -> dict:
    try:
        with open(PROFILES_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_profiles(profiles: dict) -> bool:
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        with open(PROFILES_FILE, "w", encoding="utf-8") as fh:
            json.dump(profiles, fh, indent=2, ensure_ascii=False)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title(intestazione(f" - by {AUTORE}"))
        self._imposta_icona()

        self.logger = Logger()
        self.bridge = UIBridge(self.root, self._errore_interno)
        self.barra = BarraApplicazioni(self.root)

        # --- Parametri condivisi ---
        self.username = tk.StringVar()
        self.password = tk.StringVar()
        self.enable_pw = tk.StringVar()
        self.device_type = tk.StringVar(value="cisco_ios")
        self.remote_fs = tk.StringVar(value="flash:")
        self.buff_size_kb = tk.StringVar(value=str(DEF_BUFF_KB))
        self.timeout_s = tk.StringVar(value=str(DEF_TIMEOUT))
        self.profile_name = tk.StringVar()
        # Verifica del checksum: facoltativa, spenta di suo, e vale per tutte
        # e due le schede. Ogni scheda ha i suoi widget, legati a queste
        # variabili: quello che si scrive di la' si legge anche di qua.
        self.verify_checksum = tk.BooleanVar(value=False)
        self.verify_algo = tk.StringVar(value=ALGO_DEFAULT)
        self.verify_hash = tk.StringVar()      # incollato dall'operatore

        # --- Modalita' singola ---
        self.host = tk.StringVar()
        self.operation = tk.StringVar(value="upload")
        self.upload_file = tk.StringVar()      # file locale da caricare
        self.upload_as = tk.StringVar()        # nome remoto (opzionale)
        self.download_name = tk.StringVar()    # file remoto da scaricare
        self.download_dir = tk.StringVar()     # cartella locale di destinazione
        self.restore_after = tk.BooleanVar(value=True)
        self.free_space_var = tk.StringVar(value="")
        self.test_status_var = tk.StringVar(value="")
        self.progress_var = tk.DoubleVar(value=0.0)
        self.status_var = tk.StringVar(value=tr("Pronto"))

        # --- Modalita' multi-dispositivo ---
        self.batch_operation = tk.StringVar(value="upload")
        self.batch_file = tk.StringVar()
        self.batch_as = tk.StringVar()
        self.batch_remote_name = tk.StringVar()
        self.batch_dir = tk.StringVar()
        self.batch_auto_scp = tk.BooleanVar(value=True)
        self.batch_auto_aaa = tk.BooleanVar(value=True)
        self.batch_restore = tk.BooleanVar(value=True)
        self.batch_continue = tk.BooleanVar(value=True)
        self.batch_progress_var = tk.DoubleVar(value=0.0)
        self.batch_status_var = tk.StringVar(value=tr("Pronto"))

        # --- Stato interno ---
        self.session = None            # DeviceSession attiva (modalita' singola)
        self._session_ctx = None       # Ctx con cui la sessione e' stata aperta
        self.worker = None
        self._connection_tested = False
        self._scp_applied = []         # comandi SCP applicati da noi
        self._aaa_applied = []         # comandi AAA applicati da noi
        self._transfer_widgets = []
        self._busy = False
        self._batch_running = False
        self._batch_stop = False
        self._closing = False
        # Annulla premuto prima che il worker SCP esista (listing, chiusura
        # della CLI): _run_transfer lo guarda prima di aprire il canale.
        self._annulla = False
        # Host o credenziali toccati durante un test o un trasferimento: a
        # operazione finita il test va rifatto (_cambi_durante_operazione).
        self._parametri_cambiati = False
        self._op_thread = None         # trasferimento o coda in corso, per aspettarli all'uscita
        # La chiusura della sessione la chiedono thread diversi (cambio di un
        # parametro, nuovo test, uscita): uno per volta, o due chiusure
        # insieme mandano due volte gli stessi comandi di ripristino.
        self._teardown_lock = threading.Lock()

        self._build_gui()
        self._size_window()
        self.logger.set_sink(self._append_log)
        self.bridge.start()

        for var in (self.host, self.username, self.password, self.enable_pw,
                    self.device_type, self.remote_fs):
            var.trace_add("write", self._on_connection_param_changed)
        self.device_type.trace_add("write", self._on_device_type_changed)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.log(intestazione(tr(" pronto.")))
        if self.logger.path:
            self.log(tr("Log su file: {percorso}").format(percorso=self.logger.path))
        else:
            self.log(tr("⚠ Log su file non disponibile ({cartella}): le righe restano solo nella "
                        "finestra.").format(cartella=LOG_DIR))

    # ===================================================================
    # Accessori sui parametri
    # ===================================================================
    def cmds(self) -> dict:
        return DEVICE_COMMANDS.get(self.device_type.get(), DEVICE_COMMANDS["generic"])

    def buff_bytes(self) -> int:
        try:
            kb = int(self.buff_size_kb.get())
        except (TypeError, ValueError):
            kb = DEF_BUFF_KB
        return max(MIN_BUFF_KB, min(kb, MAX_BUFF_KB)) * 1024

    def timeout_val(self) -> int:
        try:
            t = int(self.timeout_s.get())
        except (TypeError, ValueError):
            t = DEF_TIMEOUT
        return max(MIN_TIMEOUT, min(t, MAX_TIMEOUT))

    def log(self, message: str, host: str = ""):
        self.logger.log(message, host)

    def log_errore(self, exc: Exception, host: str = "", prefisso: str = "✘"):
        """Errore a log: prima la versione leggibile, poi quella originale.

        Il dettaglio si aggiunge solo quando friendly_error ha davvero
        tradotto qualcosa, altrimenti sarebbe la stessa riga stampata due
        volte. Serve al tecnico: il messaggio tradotto dice cosa fare, quello
        originale e' quello da cercare su internet.
        """
        leggibile = friendly_error(exc)
        self.log(f"{prefisso} {leggibile}", host)
        if leggibile != str(exc):
            self.log(tr("  Dettaglio: {errore}").format(errore=exc), host)

    def _errore_interno(self):
        """Eccezione in un aggiornamento della finestra: va nel log su file.

        A console ci arriva da sola; l'eseguibile pero' gira senza console,
        e li' sparirebbe senza lasciare traccia. Solo su file, non a video:
        se a rompersi e' proprio l'aggiornamento del log, passarci di nuovo
        farebbe il giro.
        """
        traceback.print_exc()
        self.logger.solo_su_file(tr("✘ Errore interno nella finestra:\n{dettaglio}").format(
            dettaglio=traceback.format_exc()))

    # ===================================================================
    # Costruzione GUI
    # ===================================================================
    def _build_gui(self):
        pad = {"padx": 6, "pady": 3}

        self._build_credentials(pad)

        # Schede e log dividono lo spazio verticale rimasto tramite un
        # PanedWindow: impacchettandoli in sequenza il log veniva espulso
        # dalla finestra appena lo spazio non bastava. Cosi' resta sempre
        # visibile e il divisorio e' trascinabile.
        self.paned = ttk.PanedWindow(self.root, orient="vertical")
        self.paned.pack(fill="both", expand=True, **pad)

        self.notebook = ttk.Notebook(self.paned)
        self.tab_single = ttk.Frame(self.notebook, padding=6)
        self.tab_batch = ttk.Frame(self.notebook, padding=6)
        self.notebook.add(self.tab_single, text=tr("  Singolo dispositivo  "))
        self.notebook.add(self.tab_batch, text=tr("  Multi-dispositivo  "))

        self.log_frame = ttk.LabelFrame(self.paned, text=tr("Log"), padding=4)

        self._build_single_tab(pad)
        self._build_batch_tab(pad)
        self._build_log(pad)

        self.paned.add(self.notebook, weight=2)
        self.paned.add(self.log_frame, weight=3)
        self.notebook.bind("<<NotebookTabChanged>>", self._sync_pane_weights)

        self._toggle_operation()
        self._toggle_batch_operation()
        self._set_transfer_enabled(False)
        self._refresh_profile_list()
        self._apply_device_type_options()

    def _imposta_icona(self):
        """Icona della finestra principale e di tutte le altre.

        Con default=True Tk la usa anche per le finestre secondarie aperte
        dopo (Info, device type, buffer, finestre di dialogo): non serve
        rimetterla ogni volta. Se il file manca il programma parte lo stesso
        con l'icona di Tk, che e' un dettaglio estetico e non un errore.
        """
        try:
            self.root.iconbitmap(default=resource_path(ICONA_NAME))
        except tk.TclError:
            pass

    # -- credenziali condivise -------------------------------------------
    def _build_credentials(self, pad):
        f = ttk.LabelFrame(self.root, text=tr("Credenziali e parametri"), padding=8)
        f.pack(fill="x", **pad)

        ttk.Label(f, text=tr("Profilo:")).grid(row=0, column=0, sticky="e", **pad)
        self.profile_combo = ttk.Combobox(f, textvariable=self.profile_name, width=26, state="readonly")
        self.profile_combo.grid(row=0, column=1, sticky="w", **pad)
        self.profile_combo.bind("<<ComboboxSelected>>", self._load_profile)
        pf = ttk.Frame(f)
        pf.grid(row=0, column=2, columnspan=2, sticky="w", **pad)
        ttk.Button(pf, text=tr("Salva"), width=8, command=self._save_profile).pack(side="left")
        ttk.Button(pf, text=tr("Elimina"), width=8, command=self._delete_profile).pack(side="left", padx=(4, 0))
        ttk.Label(pf, text=tr("(le password non vengono salvate)"), foreground="gray").pack(side="left", padx=(8, 0))

        ttk.Label(f, text=tr("Username:")).grid(row=1, column=0, sticky="e", **pad)
        ttk.Entry(f, textvariable=self.username, width=28).grid(row=1, column=1, sticky="w", **pad)
        ttk.Label(f, text=tr("Password:")).grid(row=1, column=2, sticky="e", **pad)
        ttk.Entry(f, textvariable=self.password, show="*", width=22).grid(row=1, column=3, sticky="w", **pad)

        ttk.Label(f, text=tr("Enable PW:")).grid(row=2, column=0, sticky="e", **pad)
        ttk.Entry(f, textvariable=self.enable_pw, show="*", width=28).grid(row=2, column=1, sticky="w", **pad)
        ttk.Label(f, text=tr("Device type:")).grid(row=2, column=2, sticky="e", **pad)
        dt = ttk.Frame(f)
        dt.grid(row=2, column=3, sticky="w", **pad)
        self.device_combo = ttk.Combobox(dt, textvariable=self.device_type, values=DEVICE_TYPES, width=20)
        self.device_combo.pack(side="left")
        ttk.Button(dt, text="ℹ", width=3, command=self._show_device_info).pack(side="left", padx=(2, 0))

        ttk.Label(f, text=tr("File system:")).grid(row=3, column=0, sticky="e", **pad)
        self.fs_combo = ttk.Combobox(f, textvariable=self.remote_fs, width=26)
        self.fs_combo.grid(row=3, column=1, sticky="w", **pad)

        adv = ttk.Frame(f)
        adv.grid(row=3, column=2, columnspan=2, sticky="w", **pad)
        ttk.Label(adv, text=tr("Buffer SCP (KB):")).pack(side="left")
        ttk.Entry(adv, textvariable=self.buff_size_kb, width=7).pack(side="left", padx=(4, 0))
        ttk.Button(adv, text="ℹ", width=3, command=self._show_buffer_info).pack(side="left", padx=(2, 8))
        ttk.Label(adv, text=tr("Timeout (s):")).pack(side="left")
        ttk.Entry(adv, textvariable=self.timeout_s, width=6).pack(side="left", padx=(4, 0))

        self.device_hint = ttk.Label(f, text="", foreground="gray")
        self.device_hint.grid(row=4, column=0, columnspan=4, sticky="w", **pad)

    # -- tab singolo ------------------------------------------------------
    def _build_single_tab(self, pad):
        t = self.tab_single

        conn = ttk.Frame(t)
        conn.pack(fill="x")
        ttk.Label(conn, text=tr("Host:")).pack(side="left", **pad)
        ttk.Entry(conn, textvariable=self.host, width=24).pack(side="left", **pad)
        self.test_btn = ttk.Button(conn, text=tr("🔌  Test connessione"), command=self._test_connection_click)
        self.test_btn.pack(side="left", **pad)
        self.disconnect_btn = ttk.Button(conn, text=tr("Disconnetti"), command=self._disconnect_click, state="disabled")
        self.disconnect_btn.pack(side="left", **pad)
        self.test_status_label = ttk.Label(conn, textvariable=self.test_status_var, foreground="gray")
        self.test_status_label.pack(side="left", **pad)

        op = ttk.LabelFrame(t, text=tr("Operazione"), padding=8)
        op.pack(fill="x", **pad)
        self.single_op = op

        head = ttk.Frame(op)
        head.pack(fill="x")
        self._reg(ttk.Radiobutton(head, text=tr("Upload"), variable=self.operation, value="upload",
                                  command=self._toggle_operation)).pack(side="left", **pad)
        self._reg(ttk.Radiobutton(head, text=tr("Download"), variable=self.operation, value="download",
                                  command=self._toggle_operation)).pack(side="left", **pad)
        self._reg(ttk.Checkbutton(head, text=tr("Ripristina configurazione alla disconnessione"),
                                  variable=self.restore_after,
                                  command=self._sync_restore_flag)).pack(side="right", **pad)

        body = ttk.Frame(op)
        body.pack(fill="x")
        self.single_op_body = body

        # Upload
        self.upload_frame = ttk.Frame(body)
        r1 = ttk.Frame(self.upload_frame)
        r1.pack(fill="x")
        ttk.Label(r1, text=tr("File locale:"), width=14, anchor="e").pack(side="left", **pad)
        self._reg(ttk.Entry(r1, textvariable=self.upload_file)).pack(side="left", fill="x", expand=True, **pad)
        self._reg(ttk.Button(r1, text=tr("Sfoglia..."),
                             command=lambda: self._browse_file(self.upload_file))).pack(side="left", **pad)
        r2 = ttk.Frame(self.upload_frame)
        r2.pack(fill="x")
        ttk.Label(r2, text=tr("Nome remoto:"), width=14, anchor="e").pack(side="left", **pad)
        self._reg(ttk.Entry(r2, textvariable=self.upload_as)).pack(side="left", fill="x", expand=True, **pad)
        ttk.Label(r2, text=tr("(vuoto = stesso nome del file locale)"), foreground="gray").pack(side="left", **pad)

        # Download
        self.download_frame = ttk.Frame(body)
        d1 = ttk.Frame(self.download_frame)
        d1.pack(fill="x")
        ttk.Label(d1, text=tr("File sul dispositivo:")).pack(side="left", **pad)
        self._reg(ttk.Button(d1, text=tr("Aggiorna elenco"), command=self._refresh_listing_click)).pack(side="left", **pad)
        ttk.Label(d1, textvariable=self.free_space_var, foreground="gray").pack(side="left", **pad)

        cols = ("nome", "dimensione", "data")
        self.file_tree = ttk.Treeview(self.download_frame, columns=cols, show="headings", height=6)
        for col, txt, w in (("nome", "Nome", 300), ("dimensione", "Dimensione", 110), ("data", "Data", 220)):
            self.file_tree.heading(col, text=tr(txt))
            self.file_tree.column(col, width=w, anchor="w" if col == "nome" else "e")
        self.file_tree.column("data", anchor="w")
        self.file_tree.pack(fill="both", expand=True, **pad)
        self.file_tree.bind("<<TreeviewSelect>>", self._on_file_selected)

        d2 = ttk.Frame(self.download_frame)
        d2.pack(fill="x")
        ttk.Label(d2, text=tr("File remoto:"), width=14, anchor="e").pack(side="left", **pad)
        self._reg(ttk.Entry(d2, textvariable=self.download_name)).pack(side="left", fill="x", expand=True, **pad)
        d3 = ttk.Frame(self.download_frame)
        d3.pack(fill="x")
        ttk.Label(d3, text=tr("Salva in:"), width=14, anchor="e").pack(side="left", **pad)
        self._reg(ttk.Entry(d3, textvariable=self.download_dir)).pack(side="left", fill="x", expand=True, **pad)
        self._reg(ttk.Button(d3, text=tr("Sfoglia..."),
                             command=lambda: self._browse_dir(self.download_dir))).pack(side="left", **pad)

        # La verifica sta fuori dai due riquadri perche' vale per entrambi:
        # l'hash e' quello del vendor e il file da controllare e' sempre
        # quello sull'apparato, che si sia appena mandato o appena scaricato.
        ver = ttk.Frame(op)
        ver.pack(fill="x")
        self._reg(ttk.Checkbutton(ver, text=tr("Verifica il checksum"),
                                  variable=self.verify_checksum)).pack(side="left", **pad)
        self._combo_algo(ver).pack(side="left", **pad)
        ttk.Label(ver, text=tr("Hash atteso:")).pack(side="left", **pad)
        campo_hash = self._reg(ttk.Entry(ver, textvariable=self.verify_hash))
        campo_hash.pack(side="left", fill="x", expand=True, **pad)
        Tooltip(campo_hash, tr(TOOLTIP_HASH))

        prog = ttk.LabelFrame(t, text=tr("Progresso"), padding=4)
        prog.pack(fill="x", **pad)
        ttk.Progressbar(prog, variable=self.progress_var, maximum=100).pack(fill="x", **pad)
        ttk.Label(prog, textvariable=self.status_var, anchor="w").pack(fill="x", **pad)

        btns = ttk.Frame(t)
        btns.pack(fill="x", **pad)
        self.start_btn = ttk.Button(btns, text=tr("▶  Avvia"), command=self._start)
        self.start_btn.pack(side="left", **pad)
        self.cancel_btn = ttk.Button(btns, text=tr("✕  Annulla"), command=self._cancel, state="disabled")
        self.cancel_btn.pack(side="left", **pad)

    # -- tab multi-dispositivo -------------------------------------------
    def _build_batch_tab(self, pad):
        t = self.tab_batch

        top = ttk.Frame(t)
        top.pack(fill="both", expand=True)

        left = ttk.LabelFrame(top, text=tr("Dispositivi (uno per riga)"), padding=6)
        left.pack(side="left", fill="both", expand=True, **pad)
        self.batch_hosts = scrolledtext.ScrolledText(left, height=5, width=28, wrap="none")
        self.batch_hosts.pack(fill="both", expand=True)
        hb = ttk.Frame(left)
        hb.pack(fill="x", pady=(4, 0))
        self.import_btn = ttk.Button(hb, text=tr("Importa da file..."), command=self._import_hosts)
        self.import_btn.pack(side="left")
        # Il formato del file non e' ovvio: la nota a comparsa lo spiega senza
        # costringere ad aprire la guida.
        self.import_tip = Tooltip(self.import_btn, tr(TOOLTIP_IMPORTA_HOST))
        ttk.Button(hb, text=tr("Svuota"), command=lambda: self.batch_hosts.delete("1.0", tk.END)).pack(side="left", padx=(4, 0))

        right = ttk.LabelFrame(top, text=tr("Opzioni"), padding=6)
        right.pack(side="left", fill="both", expand=True, **pad)
        ttk.Checkbutton(right, text=tr("Abilita SCP server se assente"),
                        variable=self.batch_auto_scp).pack(anchor="w")
        ttk.Checkbutton(right, text=tr("Applica AAA authorization se assente"),
                        variable=self.batch_auto_aaa).pack(anchor="w")
        ttk.Checkbutton(right, text=tr("Ripristina la configurazione a fine trasferimento"),
                        variable=self.batch_restore).pack(anchor="w")
        ttk.Checkbutton(right, text=tr("Prosegui con gli altri dispositivi in caso di errore"),
                        variable=self.batch_continue).pack(anchor="w")
        riga_verifica = ttk.Frame(right)
        riga_verifica.pack(anchor="w", fill="x")
        ttk.Checkbutton(riga_verifica, text=tr("Verifica il checksum"),
                        variable=self.verify_checksum).pack(side="left")
        self._combo_algo(riga_verifica).pack(side="left", padx=(6, 0))
        riga_hash = ttk.Frame(right)
        riga_hash.pack(anchor="w", fill="x")
        ttk.Label(riga_hash, text=tr("Hash atteso:")).pack(side="left")
        campo_hash = ttk.Entry(riga_hash, textvariable=self.verify_hash)
        campo_hash.pack(side="left", fill="x", expand=True, padx=(6, 0))
        Tooltip(campo_hash, tr(TOOLTIP_HASH))

        op = ttk.LabelFrame(t, text=tr("Operazione"), padding=8)
        op.pack(fill="x", **pad)
        head = ttk.Frame(op)
        head.pack(fill="x")
        ttk.Radiobutton(head, text=tr("Upload"), variable=self.batch_operation, value="upload",
                        command=self._toggle_batch_operation).pack(side="left", **pad)
        ttk.Radiobutton(head, text=tr("Download"), variable=self.batch_operation, value="download",
                        command=self._toggle_batch_operation).pack(side="left", **pad)

        body = ttk.Frame(op)
        body.pack(fill="x")

        self.batch_upload_frame = ttk.Frame(body)
        b1 = ttk.Frame(self.batch_upload_frame)
        b1.pack(fill="x")
        ttk.Label(b1, text=tr("File locale:"), width=14, anchor="e").pack(side="left", **pad)
        ttk.Entry(b1, textvariable=self.batch_file).pack(side="left", fill="x", expand=True, **pad)
        ttk.Button(b1, text=tr("Sfoglia..."),
                   command=lambda: self._browse_file(self.batch_file)).pack(side="left", **pad)
        b2 = ttk.Frame(self.batch_upload_frame)
        b2.pack(fill="x")
        ttk.Label(b2, text=tr("Nome remoto:"), width=14, anchor="e").pack(side="left", **pad)
        ttk.Entry(b2, textvariable=self.batch_as).pack(side="left", fill="x", expand=True, **pad)
        ttk.Label(b2, text=tr("(vuoto = stesso nome del file locale)"), foreground="gray").pack(side="left", **pad)

        self.batch_download_frame = ttk.Frame(body)
        b3 = ttk.Frame(self.batch_download_frame)
        b3.pack(fill="x")
        ttk.Label(b3, text=tr("File remoto:"), width=14, anchor="e").pack(side="left", **pad)
        ttk.Entry(b3, textvariable=self.batch_remote_name).pack(side="left", fill="x", expand=True, **pad)
        b4 = ttk.Frame(self.batch_download_frame)
        b4.pack(fill="x")
        ttk.Label(b4, text=tr("Salva in:"), width=14, anchor="e").pack(side="left", **pad)
        ttk.Entry(b4, textvariable=self.batch_dir).pack(side="left", fill="x", expand=True, **pad)
        ttk.Button(b4, text=tr("Sfoglia..."),
                   command=lambda: self._browse_dir(self.batch_dir)).pack(side="left", **pad)
        ttk.Label(self.batch_download_frame,
                  text=tr("I file vengono salvati come <host>_<nomefile>."),
                  foreground="gray").pack(anchor="w", **pad)

        prog = ttk.Frame(t)
        prog.pack(fill="x", **pad)
        ttk.Progressbar(prog, variable=self.batch_progress_var, maximum=100).pack(fill="x", **pad)
        ttk.Label(prog, textvariable=self.batch_status_var, anchor="w").pack(fill="x", **pad)

        btns = ttk.Frame(t)
        btns.pack(fill="x", **pad)
        self.batch_start_btn = ttk.Button(btns, text=tr("▶  Avvia coda"), command=self._start_batch)
        self.batch_start_btn.pack(side="left", **pad)
        self.batch_stop_btn = ttk.Button(btns, text=tr("✕  Ferma"), command=self._stop_batch, state="disabled")
        self.batch_stop_btn.pack(side="left", **pad)

        res = ttk.LabelFrame(t, text=tr("Riepilogo"), padding=4)
        res.pack(fill="both", expand=True, **pad)
        cols = ("host", "esito", "dettaglio")
        self.batch_tree = ttk.Treeview(res, columns=cols, show="headings", height=4)
        for col, txt, w in (("host", "Host", 160), ("esito", "Esito", 90), ("dettaglio", "Dettaglio", 500)):
            self.batch_tree.heading(col, text=tr(txt))
            self.batch_tree.column(col, width=w, anchor="w")
        self.batch_tree.pack(fill="both", expand=True)
        self.batch_tree.tag_configure("ok", foreground="green")
        self.batch_tree.tag_configure("err", foreground="red")
        self.batch_tree.tag_configure("warn", foreground="#b8860b")   # giallo scuro, leggibile
        self.batch_tree.tag_configure("run", foreground="blue")

    # -- log ---------------------------------------------------------------
    def _build_log(self, pad):
        f = self.log_frame
        self.log_area = scrolledtext.ScrolledText(f, height=8, state="disabled", wrap="word")
        self.log_area.pack(fill="both", expand=True)
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(4, 0))
        ttk.Button(b, text=tr("Pulisci"), command=self._clear_log).pack(side="left")
        ttk.Button(b, text=tr("Apri cartella log"), command=self._open_log_dir).pack(side="left", padx=(4, 0))
        # A destra: riguarda tutto il programma, non solo il log.
        ttk.Button(b, text=tr("ℹ  Info"), command=self._show_guida).pack(side="right")
        # Accanto a Info, per lo stesso motivo: la lingua vale per tutto.
        self._lingue = {tr("Automatica"): "auto", "Italiano": "it", "English": "en"}
        self.lingua_combo = ttk.Combobox(b, values=list(self._lingue), state="readonly", width=11)
        self.lingua_combo.set({v: k for k, v in self._lingue.items()}[carica_lingua()])
        self.lingua_combo.bind("<<ComboboxSelected>>", self._cambia_lingua)
        self.lingua_combo.pack(side="right", padx=(0, 8))
        ttk.Label(b, text=tr("Lingua:")).pack(side="right", padx=(0, 4))

    def _size_window(self):
        """Dimensiona la finestra su quanto serve davvero.

        Il minimo e' volutamente piu' basso dell'ingombro naturale: sotto quella
        soglia il PanedWindow stringe le due sezioni invece di far sparire il log.
        """
        self.root.update_idletasks()
        # Senza un'altezza esplicita il notebook chiede quella della scheda piu'
        # alta e non si lascia comprimere: il log finirebbe fuori dalla finestra
        # appena lo spazio scarseggia. Con l'altezza fissata alla scheda singola
        # il notebook cede per primo, e cresce comunque quando c'e' posto.
        self.notebook.configure(height=max(280, self.tab_single.winfo_reqheight()))
        self.root.update_idletasks()

        w = max(980, self.root.winfo_reqwidth())
        h = max(720, self.root.winfo_reqheight())
        # mai piu' alta dello schermo disponibile
        h = min(h, max(600, self.root.winfo_screenheight() - 120))
        w = min(w, self.root.winfo_screenwidth() - 40)
        self.root.geometry(f"{w}x{h}")
        # Il minimo segue quello che c'e' dentro la scheda: ogni riga in piu'
        # nel riquadro Operazione va scalata dal log, e sotto una certa
        # altezza il log smette di essere leggibile. Lo controlla test-layout.
        self.root.minsize(780, 590)

    def _reg(self, widget):
        """Registra un widget da abilitare/disabilitare con la sezione trasferimento."""
        self._transfer_widgets.append(widget)
        return widget

    def _combo_algo(self, parent):
        """Tendina dell'algoritmo di hash, una per scheda.

        Sono due widget sulla stessa variabile: la scelta resta una sola e si
        legge da tutte e due le schede. Non passa da _reg apposta — il giro
        abilita/disabilita rimette i widget su "normal", e su una combobox
        vorrebbe dire renderla scrivibile a mano.
        """
        return ttk.Combobox(parent, textvariable=self.verify_algo, state="readonly",
                            values=list(ALGORITMI_HASH), width=8)

    # ===================================================================
    # Log e stato GUI (eseguiti sul main thread tramite bridge)
    # ===================================================================
    def _append_log(self, line: str):
        self.bridge.call(self._append_log_ui, line)

    def _append_log_ui(self, line: str):
        self.log_area.configure(state="normal")
        self.log_area.insert(tk.END, line)
        self.log_area.see(tk.END)
        self.log_area.configure(state="disabled")

    def _clear_log(self):
        self.log_area.configure(state="normal")
        self.log_area.delete("1.0", tk.END)
        self.log_area.configure(state="disabled")

    def _open_log_dir(self):
        if not self.logger.path:
            messagebox.showinfo(tr("Log"), tr("Il log su file non e' disponibile."))
            return
        try:
            os.startfile(LOG_DIR)  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            messagebox.showinfo(tr("Log"), tr("Cartella log:\n{cartella}").format(cartella=LOG_DIR))

    def _cambia_lingua(self, _event=None):
        """Salva la lingua scelta nella tendina. Vale dal prossimo avvio: i
        testi si scrivono quando si costruisce la finestra, e ridisegnarla a
        meta' di un trasferimento non vale il rischio. L'avviso e' nella
        lingua scelta, che e' quella che chi l'ha scelta sa leggere."""
        scelta = self._lingue[self.lingua_combo.get()]
        if not salva_lingua(scelta):
            messagebox.showerror(tr("Lingua"), tr("Impossibile scrivere in {file}").format(file=IMPOSTAZIONI_FILE))
            return
        nuova = lingua_da_usare(scelta)
        if nuova != LINGUA:
            messagebox.showinfo(tr("Lingua", nuova),
                                tr("La nuova lingua vale dal prossimo avvio del programma.", nuova))

    def _set_transfer_enabled(self, enabled: bool):
        for widget in self._transfer_widgets:
            try:
                widget.configure(state=("normal" if enabled else "disabled"))
            except tk.TclError:
                pass
        self.start_btn.configure(state="normal" if enabled else "disabled")

    def _set_test_status(self, text, color):
        self.test_status_var.set(text)
        self.test_status_label.configure(foreground=color)

    def _set_progress(self, pct, text, stato="corso"):
        """Barra, riga di stato e pulsante nella barra delle applicazioni.

        Le tre cose si muovono insieme apposta: passando tutto da qui non
        puo' capitare che la finestra dica una cosa e l'icona un'altra.

        `stato` decide cosa disegnare sull'icona ed e' esplicito invece di
        essere dedotto dal testo: "corso" avanzamento normale, "errore" barra
        rossa, "avviso" barra gialla (finito, ma c'e' da controllare),
        "fermo" nessuna barra.
        """
        self.progress_var.set(pct)
        self.status_var.set(text)
        if stato == "errore":
            self.barra.errore()
        elif stato == "avviso":
            self.barra.avviso()
        elif stato == "fermo":
            self.barra.spegni()
        else:
            self.barra.avanzamento(pct)

    def _ask_yn(self, title, message) -> bool:
        """Domanda si'/no da un thread worker, senza toccare Tk fuori dal main thread."""
        result = {}
        done = threading.Event()

        def show():
            try:
                result["v"] = messagebox.askyesno(title, message, parent=self.root)
            finally:
                done.set()

        self.bridge.call(show)
        if not done.wait(timeout=300):
            return False
        return bool(result.get("v"))

    # ===================================================================
    # Profili
    # ===================================================================
    def _refresh_profile_list(self):
        names = sorted(load_profiles().keys())
        self.profile_combo.configure(values=names)

    def _load_profile(self, _event=None):
        prof = load_profiles().get(self.profile_name.get())
        if not prof:
            return
        self.host.set(prof.get("host", ""))
        self.username.set(prof.get("username", ""))
        self.device_type.set(prof.get("device_type", "cisco_ios"))
        self.remote_fs.set(prof.get("remote_fs", "flash:"))
        self.buff_size_kb.set(str(prof.get("buff_kb", DEF_BUFF_KB)))
        self.timeout_s.set(str(prof.get("timeout", DEF_TIMEOUT)))
        self.log(tr("Profilo caricato: {nome}").format(nome=self.profile_name.get()))

    def _save_profile(self):
        name = self.profile_name.get().strip()
        if not name:
            name = self.host.get().strip()
        if not name:
            messagebox.showwarning(tr("Profilo"), tr("Indica un nome profilo (o compila il campo Host)."))
            return
        profiles = load_profiles()
        # La tendina dei profili non si scrive: caricato un profilo, Salva
        # finisce su quello, e senza domanda lo riscriverebbe in silenzio.
        if name in profiles and not messagebox.askyesno(
                tr("Profilo"), tr("Il profilo '{nome}' esiste gia'.\n\n"
                                  "Lo sovrascrivo con i valori attuali?").format(nome=name)):
            return
        profiles[name] = {
            "host": self.host.get().strip(),
            "username": self.username.get().strip(),
            "device_type": self.device_type.get(),
            "remote_fs": self.remote_fs.get().strip(),
            # I valori in uso, non il testo dei campi: "pippo" nel buffer
            # vale 128 per il programma, e 128 e' quello che va salvato.
            "buff_kb": self.buff_bytes() // 1024,
            "timeout": self.timeout_val(),
        }
        if save_profiles(profiles):
            self.profile_name.set(name)
            self._refresh_profile_list()
            self.log(tr("Profilo salvato: {nome}  ({file})").format(nome=name, file=PROFILES_FILE))
        else:
            messagebox.showerror(tr("Profilo"), tr("Impossibile scrivere in {file}").format(file=PROFILES_FILE))

    def _delete_profile(self):
        name = self.profile_name.get().strip()
        profiles = load_profiles()
        if name not in profiles:
            return
        if not messagebox.askyesno(tr("Profilo"), tr("Eliminare il profilo '{nome}'?").format(nome=name)):
            return
        del profiles[name]
        if not save_profiles(profiles):
            messagebox.showerror(tr("Profilo"), tr("Impossibile scrivere in {file}").format(file=PROFILES_FILE))
            return
        self.profile_name.set("")
        self._refresh_profile_list()
        self.log(tr("Profilo eliminato: {nome}").format(nome=name))

    # ===================================================================
    # Reazioni ai cambi di parametro
    # ===================================================================
    def _on_device_type_changed(self, *_):
        self._apply_device_type_options()

    def _apply_device_type_options(self):
        c = self.cmds()
        self.fs_combo.configure(values=c["fs_options"])
        if not c["cli"]:
            hint = tr("Modalita' generica: nessun comando CLI, nessuna verifica, solo trasferimento SCP.")
        elif not c["scp_enable"]:
            hint = tr("{piattaforma}: verifica e abilitazione automatica dell'SCP server non "
                      "disponibili — assicurati che sia gia' attivo.").format(piattaforma=tr(c["label"]))
        else:
            hint = tr("{piattaforma}: verifica e abilitazione automatica dell'SCP server "
                      "supportate.").format(piattaforma=tr(c["label"]))
        self.device_hint.configure(text=hint)

    def _on_connection_param_changed(self, *_):
        if self._busy:
            # Test o trasferimento in corso: la sessione non si chiude sotto i
            # piedi dell'operazione, ma il cambio non va perso. Fino alla
            # 5.2.5 si perdeva: la finestra mostrava il nuovo host e il
            # prossimo Avvia andava al vecchio.
            self._parametri_cambiati = True
            return
        if not self._connection_tested:
            return
        self._connection_tested = False
        self._set_transfer_enabled(False)
        self.disconnect_btn.configure(state="disabled")
        self._set_test_status(tr("⚠ Parametri modificati — ripeti il test"), "orange")
        self._file_tree_clear()
        # Chiusura e ripristino su un thread: netmiko.disconnect() puo'
        # bloccare per secondi e non deve congelare la finestra.
        threading.Thread(target=self._teardown_session, daemon=True).start()

    def _cambi_durante_operazione(self):
        """A operazione finita (main thread): se nel frattempo host o
        credenziali sono cambiati, il test va invalidato adesso."""
        if self._parametri_cambiati:
            self._parametri_cambiati = False
            self._on_connection_param_changed()

    # ===================================================================
    # Test connessione
    # ===================================================================
    def _validate_connection_fields(self) -> bool:
        # Il File system vuoto diventava "/": "dir /" e un upload nella radice,
        # invece di un campo da compilare.
        for var, label in ((self.host, "Host"), (self.username, "Username"),
                           (self.password, "Password"), (self.remote_fs, "File system")):
            if not var.get().strip():
                messagebox.showwarning(tr("Campo mancante"),
                                       tr("Il campo '{campo}' e' obbligatorio.").format(campo=label))
                return False
        return True

    def _test_connection_click(self):
        if self._closing or not self._validate_connection_fields():
            return
        self.test_btn.configure(state="disabled")
        self._set_test_status(tr("Connessione in corso..."), "gray")
        # Un nuovo test apre un ciclo nuovo: l'esito del trasferimento
        # precedente non deve restare appeso all'icona.
        self.barra.spegni()
        ctx = Ctx(self)   # snapshot sul main thread
        threading.Thread(target=self._test_connection_thread, args=(ctx,), daemon=True).start()

    def _test_connection_thread(self, ctx: Ctx):
        host = ctx.host
        self._busy = True
        try:
            self._teardown_session()
            self.log(tr("Test connessione a {host}...").format(host=host), host)

            if not ctx.cmds["cli"]:
                # Modalita' generica: verifichiamo solo che l'SSH risponda.
                probe = paramiko.SSHClient()
                probe.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                try:
                    probe.connect(hostname=host, username=ctx.username, password=ctx.password,
                                  timeout=ctx.timeout, allow_agent=False, look_for_keys=False)
                finally:
                    # Anche a connessione fallita: con la password sbagliata
                    # paramiko lascia la SSH aperta, e sugli apparati a
                    # sessione singola occuperebbe l'unica vty.
                    probe.close()
                self.log(tr("✔ SSH raggiungibile (modalita' generica, nessuna verifica CLI)."), host)
            else:
                self._open_session(ctx, initial=True)

            self._connection_tested = True
            self.bridge.call(self._set_test_status, tr("✔ Connesso"), "green")
            self.bridge.call(self._set_transfer_enabled, True)
            self.bridge.call(self.disconnect_btn.configure, {"state": "normal"})

        except Exception as e:
            self._connection_tested = False
            self.log_errore(e, host, tr("✘ Test fallito:"))
            self.bridge.call(self._set_test_status, tr("✘ Connessione fallita"), "red")
            self.bridge.call(self._set_transfer_enabled, False)
            # Se la sessione si era aperta e a fallire sono stati i controlli
            # dopo, non deve restare appesa: "Disconnetti" e' spento, e su un
            # apparato a sessione singola terrebbe occupata l'unica vty.
            # Quello che nel frattempo era stato applicato viene tolto.
            self._teardown_session()
        finally:
            self._busy = False
            self.bridge.call(self.test_btn.configure, {"state": "normal"})
            self.bridge.call(self._cambi_durante_operazione)

    def _open_session(self, ctx: Ctx, initial=False):
        """Apre la sessione CLI e, al primo giro, esegue i controlli."""
        session = DeviceSession(ctx, lambda m: self.log(m, ctx.host), self._ask_yn)
        session.connect()
        self.session = session
        self._session_ctx = ctx     # serve al ripristino, anche se poi la GUI cambia

        if initial:
            self._scp_applied += session.ensure_scp()
            self._aaa_applied += session.ensure_aaa()

        self._refresh_listing(ctx)

    def _refresh_listing(self, ctx: Ctx):
        if not self.session:
            return None
        raw, entries, free = self.session.listing()
        if raw:
            self.log(tr("Contenuto {fs}:\n{elenco}").format(fs=ctx.fs, elenco=raw), ctx.host)
        self.bridge.call(self._fill_file_tree, entries, free)
        return free

    def _fill_file_tree(self, entries, free):
        self._file_tree_clear()
        for e in entries:
            self.file_tree.insert("", tk.END, values=(e["name"], human_size(e["size"]), e["date"]))
        self.free_space_var.set(tr("Spazio libero: {spazio}").format(spazio=human_size(free))
                                if free is not None else "")

    def _file_tree_clear(self):
        for item in self.file_tree.get_children():
            self.file_tree.delete(item)

    def _on_file_selected(self, _event=None):
        sel = self.file_tree.selection()
        if sel:
            self.download_name.set(self.file_tree.item(sel[0], "values")[0])

    def _refresh_listing_click(self):
        if not self.session:
            self.log(tr("Nessuna sessione attiva: esegui prima il test connessione."))
            return
        ctx = self._session_ctx or Ctx(self)
        threading.Thread(target=lambda: self._safe(self._refresh_listing, ctx), daemon=True).start()

    def _safe(self, fn, *args):
        try:
            return fn(*args)
        except Exception as e:
            self.log_errore(e)
            return None

    # ===================================================================
    # Disconnessione e ripristino
    # ===================================================================
    def _sync_restore_flag(self):
        """La checkbox va letta al momento della disconnessione, non a quello
        della connessione: la riporta sul Ctx della sessione aperta."""
        if self._session_ctx:
            self._session_ctx.restore = self.restore_after.get()

    def _cleanup_commands(self, ctx: Ctx = None, log=None):
        """Comandi da mandare per annullare le modifiche fatte dal programma."""
        return comandi_ripristino(ctx or self._session_ctx,
                                  self._scp_applied + self._aaa_applied, log)

    def _teardown_session(self):
        """Chiude la sessione CLI e ripristina la configurazione. Va chiamata
        da un thread worker: fa I/O di rete che bloccherebbe la finestra."""
        with self._teardown_lock:
            ctx = self._session_ctx
            cleanup = self._cleanup_commands(ctx, lambda m: self.log(m, ctx.host if ctx else ""))

            if self.session:
                self.session.close()
                self.session = None

            if cleanup and ctx:
                restore_config(ctx, cleanup, lambda m: self.log(m, ctx.host))
            self._scp_applied = []
            self._aaa_applied = []
            self._session_ctx = None

    def _disconnect_click(self):
        self.disconnect_btn.configure(state="disabled")
        self._connection_tested = False
        self._set_transfer_enabled(False)
        self._set_test_status(tr("Disconnesso"), "gray")
        self._file_tree_clear()
        self.free_space_var.set("")
        threading.Thread(target=self._teardown_and_log, daemon=True).start()

    def _teardown_and_log(self):
        self._teardown_session()
        self.log(tr("Sessione chiusa."))

    # ===================================================================
    # Trasferimento singolo
    # ===================================================================
    def _validate_verify_fields(self, operazione: str) -> bool:
        """Con la spunta attiva l'hash e' obbligatorio, e deve essere un hash.

        Il controllo si fa prima di partire, non a trasferimento finito: un
        hash sbagliato scoperto dopo dieci minuti di upload verrebbe letto
        come "file corrotto", e si rifarebbe tutto per niente.
        """
        if not self.verify_checksum.get():
            return True
        c = self.cmds()
        # In download l'hash lo calcola il programma sulla copia scaricata: il
        # comando dell'apparato serve solo in upload.
        if operazione == "upload" and not c["verify"]:
            # Meglio dirlo adesso che scrivere "non disponibile" nel log a
            # trasferimento finito, quando chi ha messo la spunta guarda la
            # riga di stato e non il log.
            messagebox.showwarning(
                tr("Verifica non disponibile"),
                tr("Su {piattaforma} il programma non sa chiedere il checksum "
                   "all'apparato.\n\nTogli la spunta della verifica, oppure "
                   "controllalo a mano a trasferimento finito.").format(piattaforma=tr(c["label"])))
            return False
        _, problema = normalizza_hash(self.verify_hash.get(), self.verify_algo.get())
        if problema:
            messagebox.showwarning(tr("Hash da verificare"), problema)
            return False
        return True

    def _validate_transfer_fields(self) -> bool:
        if not self._validate_verify_fields(self.operation.get()):
            return False
        if self.operation.get() == "upload":
            path = self.upload_file.get().strip()
            if not path or not os.path.isfile(path):
                messagebox.showwarning(tr("File mancante"), tr("Seleziona un file locale valido."))
                return False
        else:
            if not self.download_name.get().strip():
                messagebox.showwarning(tr("Campo mancante"), tr("Indica il file remoto da scaricare."))
                return False
            dest = self.download_dir.get().strip()
            if not dest:
                messagebox.showwarning(tr("Campo mancante"), tr("Seleziona la cartella di destinazione."))
                return False
            if not os.path.isdir(dest):
                messagebox.showwarning(tr("Cartella non valida"),
                                       tr("La cartella non esiste:\n{cartella}").format(cartella=dest))
                return False
            if not os.access(dest, os.W_OK):
                messagebox.showwarning(tr("Cartella non scrivibile"),
                                       tr("Non hai permessi di scrittura su:\n{cartella}").format(cartella=dest))
                return False
        return True

    def _start(self):
        if self._closing or self._busy:
            return
        if self._batch_running:
            messagebox.showinfo(tr("Coda in corso"),
                                tr("E' in corso un'elaborazione multi-dispositivo: "
                                   "attendi che finisca oppure fermala."))
            return
        if not self._connection_tested:
            messagebox.showinfo(tr("Test richiesto"), tr("Esegui prima il test connessione."))
            return
        if not self._validate_transfer_fields():
            return

        self._busy = True
        self._annulla = False
        # I campi dell'operazione si spengono fino a fine trasferimento: i
        # parametri sono gia' stati fotografati, e un file cambiato a meta'
        # corsa non cambierebbe niente se non l'idea di cosa sta passando.
        self._set_transfer_enabled(False)
        self.cancel_btn.configure(state="normal")
        self.test_btn.configure(state="disabled")
        self.disconnect_btn.configure(state="disabled")
        self._set_progress(0.0, tr("In corso..."))

        self._op_thread = threading.Thread(target=self._run_transfer,
                                           args=(self._ctx_trasferimento(),), daemon=True)
        self._op_thread.start()

    def _ctx_trasferimento(self) -> Ctx:
        """Parametri del trasferimento, fotografati sul main thread.

        Si parte dal Ctx della sessione aperta: host, credenziali e
        piattaforma sono quelli su cui il test e' riuscito, e cambiarli
        obbliga a rifarlo. Buffer, timeout e verifica invece si possono
        cambiare fra un trasferimento e l'altro senza rifare niente, quindi
        si rileggono adesso: nel Ctx della sessione c'e' quello che c'era al
        momento del test, e la spunta della verifica messa dopo non ci
        sarebbe — il trasferimento finirebbe "Completato" senza che nessuno
        abbia controllato niente.
        """
        ctx = copy.copy(self._session_ctx or Ctx(self))
        ctx.operation = self.operation.get()
        ctx.upload_file = self.upload_file.get().strip()
        ctx.upload_as = self.upload_as.get().strip()
        ctx.download_name = self.download_name.get().strip()
        ctx.download_dir = self.download_dir.get().strip()
        ctx.buff = self.buff_bytes()
        ctx.timeout = self.timeout_val()
        ctx.leggi_verifica(self)
        return ctx

    def _cancel(self):
        # Il flag serve quando il worker non c'e' ancora (listing, chiusura
        # della CLI): fino alla 5.2.5 l'Annulla premuto li' andava perso e il
        # trasferimento partiva lo stesso.
        self._annulla = True
        worker = self.worker       # letto una volta: il thread puo' azzerarlo intanto
        if worker:
            worker.cancel()
        self.log(tr("Annullamento richiesto..."))

    def _run_transfer(self, ctx: Ctx):
        host = ctx.host
        is_upload = ctx.operation == "upload"
        transferred_remote = None
        da_verificare = None    # file sull'apparato da controllare, a trasferimento riuscito
        cli_chiusa = False      # la sessione CLI e' stata chiusa per far posto all'SCP

        try:
            # 0. Percorsi e domande, prima di toccare le sessioni: un "no"
            #    qui non deve costare la chiusura e riapertura della CLI.
            if is_upload:
                wanted = ctx.upload_as or os.path.basename(ctx.upload_file)
                remote_path, _ = resolve_remote_path(wanted, ctx.fs)
            else:
                remote_path, local_name = resolve_remote_path(ctx.download_name, ctx.fs)
                local_path = os.path.join(ctx.download_dir, local_name)
                if os.path.exists(local_path) and not self._ask_yn(
                        tr("File esistente"),
                        tr("Il file esiste gia':\n{percorso}\n\nLo sovrascrivo?").format(percorso=local_path)):
                    self.log(tr("Download annullato dall'utente."), host)
                    return

            # 1. Controllo spazio (solo upload, solo se il device lo riporta),
            #    sul filesystem dove il file finira': "Nome remoto" puo'
            #    indicarne uno diverso da quello del campo File system.
            if is_upload and self.session:
                needed = os.path.getsize(ctx.upload_file)
                altro = altro_filesystem(remote_path, ctx.fs)
                free = self.session.listing(altro)[2] if altro else self._refresh_listing(ctx)
                if free is None:
                    self.log(tr("• Spazio libero non riportato dall'apparato: controllo saltato."), host)
                elif needed > free:
                    self.log(tr("✘ Spazio insufficiente: liberi {liberi}, necessari {necessari}.").format(
                        liberi=human_size(free), necessari=human_size(needed)), host)
                    if not self._ask_yn(tr("Spazio insufficiente"),
                                        tr("Sul dispositivo risultano liberi {liberi} ma servono "
                                           "{necessari}.\n\nProcedo comunque?").format(
                                            liberi=human_size(free), necessari=human_size(needed))):
                        self.log(tr("Trasferimento annullato: spazio insufficiente."), host)
                        return
                else:
                    self.log(tr("✔ Spazio sufficiente: liberi {liberi}, necessari {necessari}.").format(
                        liberi=human_size(free), necessari=human_size(needed)), host)

            # 2. Chiusura della sessione CLI: il canale SSH deve restare libero
            if self.session:
                self.log(tr("Chiudo la sessione CLI per liberare il canale SSH..."), host)
                self.session.close()
                self.session = None
                cli_chiusa = True

            # 3. Trasferimento
            self.worker = TransferWorker(
                host, ctx.username, ctx.password, ctx.buff, ctx.timeout,
                lambda m: self.log(m, host),
                lambda pct, text: self.bridge.call(self._set_progress, pct, text),
            )
            if self._annulla or self._closing:
                # Annulla (o uscita) arrivato prima che il canale SCP esistesse.
                # Il controllo sta DOPO l'assegnazione: premuto da qui in poi,
                # Annulla trova il worker e lo ferma lui.
                raise InterruptedError(tr("annullato prima di partire"))
            self.worker.connect()

            if is_upload:
                transferred_remote = remote_path
                self.worker.upload(ctx.upload_file, remote_path)
                transferred_remote = None      # completato: niente da ripulire
                da_verificare = remote_path    # lo controlla l'apparato
            else:
                self.worker.download(remote_path, local_path)
                da_verificare = local_path     # lo controlla il programma

            if self.worker.senza_conferma and not ctx.verify:
                self.bridge.call(self._set_progress, 100.0,
                                 tr("⚠ Completato senza conferma finale dell'apparato"), "avviso")
            else:
                self.bridge.call(self._set_progress, 100.0, tr("Completato"))

        except InterruptedError:
            self.log(tr("Trasferimento annullato."), host)
            self.bridge.call(self._set_progress, 0.0, tr("Annullato"), "fermo")
        except Exception as e:
            self.log_errore(e, host)
            self.bridge.call(self._set_progress, 0.0, tr("Errore"), "errore")
        finally:
            if self.worker:
                # Rifiutato prima di accettare il file: niente di incompleto a
                # bordo. Proporre di cancellarlo vorrebbe dire cancellare con
                # delete /force un file con quel nome che c'era gia'.
                if not self.worker.file_accettato:
                    transferred_remote = None
                self.worker.disconnect()
                self.worker = None
            if self._closing:
                # Si sta uscendo: nessuna sessione da riaprire. Il file
                # parziale, se c'e', resta da togliere a mano: lo si scrive,
                # perche' la domanda non ci sara'.
                if transferred_remote:
                    self.log(tr("⚠ Uscita a trasferimento interrotto: sull'apparato puo' essere "
                                "rimasto un file incompleto, {percorso}").format(percorso=transferred_remote), host)
            else:
                if cli_chiusa:
                    # Riapre la sessione CLI, ma solo se era stata chiusa: un
                    # "no" alla domanda sullo spazio la lascia aperta com'era,
                    # e aprirne una seconda sopra fallirebbe sugli apparati a
                    # sessione singola. Il file parziale va rimosso e l'utente
                    # deve poter fare un altro trasferimento senza rifare il test.
                    self._restore_session(ctx, transferred_remote)
                elif transferred_remote:
                    # Nessuna sessione CLI da riaprire (modalita' generica):
                    # la domanda sul file incompleto non ci sara'.
                    self.log(tr("⚠ Sull'apparato puo' essere rimasto un file incompleto, "
                                "da togliere a mano: {percorso}").format(percorso=transferred_remote), host)
                # La verifica viene dopo: in upload il comando lo manda la
                # sessione CLI, che durante il trasferimento era chiusa. Solo
                # a trasferimento riuscito — su uno fallito non c'e' niente da
                # confrontare.
                if da_verificare:
                    self._verifica_checksum(ctx, da_verificare)
            self._busy = False
            self.bridge.call(self._finish_transfer_ui)

    def _restore_session(self, ctx: Ctx, partial_remote):
        """Riapre la sessione CLI dopo il trasferimento e ripulisce l'eventuale
        file parziale rimasto sul dispositivo."""
        if not ctx.cmds["cli"]:
            return
        host = ctx.host
        try:
            self.log(tr("Riapro la sessione CLI..."), host)
            session = DeviceSession(ctx, lambda m: self.log(m, host), self._ask_yn)
            session.connect()
            self.session = session
            self._session_ctx = ctx

            if partial_remote and not ctx.cmds["delete"]:
                self.log(tr("⚠ Sull'apparato puo' essere rimasto un file incompleto: {percorso}. "
                            "Su questa piattaforma il programma non sa cancellarlo: va tolto a "
                            "mano.").format(percorso=partial_remote), host)
            elif partial_remote:
                if self._ask_yn(tr("File parziale"),
                                tr("Sul dispositivo potrebbe essere rimasto un file incompleto:\n"
                                   "{percorso}\n\nLo rimuovo?").format(percorso=partial_remote)):
                    session.delete(partial_remote)

            self._refresh_listing(ctx)
        except Exception as e:
            self.log_errore(e, host, tr("⚠ Sessione CLI non riaperta:"))
            self._connection_tested = False
            # Se a fallire e' stato il listing la sessione e' aperta, ma
            # "Disconnetti" sta per spegnersi: va chiusa qui, o sugli apparati
            # a sessione singola terrebbe occupata l'unica vty.
            if self.session:
                self.session.close()
                self.session = None
            if self._cleanup_commands(ctx):
                self.log(tr("  Le modifiche di configurazione applicate restano attive: "
                            "usa 'Test connessione' e poi 'Disconnetti' per rimuoverle."), host)

    def _verifica_checksum(self, ctx: Ctx, percorso):
        """Controlla il checksum del file appena trasferito (modalita' singola).

        In upload lo calcola l'apparato sul file che ha a bordo; in download
        il programma sulla copia salvata sul PC, che e' quella che si usera'.

        L'esito finisce sulla riga di stato qualunque sia: con la spunta
        messa, un "Completato" da solo direbbe che il controllo e' andato
        bene anche quando non si e' potuto fare. Non fatto o non capito vuol
        dire barra gialla e riga che comincia con l'avviso.
        """
        if not ctx.verify:
            return
        non_fatta = tr("⚠ Completato — checksum non verificato")
        try:
            if ctx.operation == "download":
                esito, dettaglio = verifica_locale(percorso, ctx.verify_hash, ctx.verify_algo,
                                                   lambda m: self.log(m, ctx.host))
            elif not self.session:
                self.log(tr("⚠ Checksum non verificato: la sessione CLI non e' disponibile."), ctx.host)
                self.bridge.call(self._set_progress, 100.0, non_fatta, "avviso")
                return
            else:
                esito, dettaglio = self.session.verifica(percorso, ctx.verify_hash, ctx.verify_algo)
        except Exception as e:
            self.log_errore(e, ctx.host, tr("⚠ Verifica del checksum non riuscita:"))
            self.bridge.call(self._set_progress, 100.0, non_fatta, "avviso")
            return
        if esito is False:
            # Il file e' arrivato, ma non e' quello giusto: la finestra non
            # puo' restare su "Completato" come se niente fosse.
            self.bridge.call(self._set_progress, 100.0,
                             tr("Trasferito, ma il checksum NON corrisponde"), "errore")
        elif esito is None:
            self.bridge.call(self._set_progress, 100.0,
                             tr("⚠ Completato — {dettaglio}").format(dettaglio=dettaglio), "avviso")
        else:
            self.bridge.call(self._set_progress, 100.0, tr("Completato — {dettaglio}").format(dettaglio=dettaglio))

    def _finish_transfer_ui(self):
        self._cambi_durante_operazione()
        self.cancel_btn.configure(state="disabled")
        self.test_btn.configure(state="normal")
        if self._connection_tested:
            self._set_transfer_enabled(True)
            self.disconnect_btn.configure(state="normal")
            self._set_test_status(tr("✔ Connesso — pronto per un altro trasferimento"), "green")
        else:
            self._set_transfer_enabled(False)
            self.disconnect_btn.configure(state="disabled")
            self._set_test_status(tr("⚠ Ripeti il test connessione"), "orange")

    # ===================================================================
    # Coda multi-dispositivo
    # ===================================================================
    def _batch_host_list(self):
        raw = self.batch_hosts.get("1.0", tk.END)
        hosts, seen = [], set()
        for line in raw.splitlines():
            h = line.strip()
            if not h or h.startswith("#"):
                continue
            if h not in seen:
                seen.add(h)
                hosts.append(h)
        return hosts

    def _import_hosts(self):
        path = filedialog.askopenfilename(title=tr("Importa elenco host"),
                                          filetypes=[(tr("File di testo"), "*.txt *.csv"),
                                                     (tr("Tutti i file"), "*.*")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                content = fh.read()
        except OSError as e:
            messagebox.showerror(tr("Importazione"), tr("Impossibile leggere il file:\n{errore}").format(errore=e))
            return
        self.batch_hosts.insert(tk.END, ("\n" if self.batch_hosts.get("1.0", tk.END).strip() else "") + content.strip())
        self.log(tr("Elenco host importato da {file}").format(file=path))

    def _validate_batch(self) -> bool:
        if not self._batch_host_list():
            messagebox.showwarning(tr("Nessun dispositivo"), tr("Inserisci almeno un host."))
            return False
        if not self.username.get().strip() or not self.password.get().strip():
            messagebox.showwarning(tr("Credenziali"), tr("Username e password sono obbligatori."))
            return False
        if not self.remote_fs.get().strip():
            messagebox.showwarning(tr("Campo mancante"),
                                   tr("Il campo '{campo}' e' obbligatorio.").format(campo="File system"))
            return False
        if not self._validate_verify_fields(self.batch_operation.get()):
            return False
        if self.batch_operation.get() == "upload":
            if not os.path.isfile(self.batch_file.get().strip()):
                messagebox.showwarning(tr("File mancante"), tr("Seleziona un file locale valido."))
                return False
        else:
            if not self.batch_remote_name.get().strip():
                messagebox.showwarning(tr("Campo mancante"), tr("Indica il file remoto da scaricare."))
                return False
            dest = self.batch_dir.get().strip()
            if not os.path.isdir(dest):
                messagebox.showwarning(tr("Cartella non valida"), tr("Seleziona una cartella di destinazione valida."))
                return False
            if not os.access(dest, os.W_OK):
                messagebox.showwarning(tr("Cartella non scrivibile"),
                                       tr("Non hai permessi di scrittura su:\n{cartella}").format(cartella=dest))
                return False
            # In coda nessuno puo' rispondere a meta' giro: la domanda sui file
            # di un giro precedente si fa adesso, una volta per tutti.
            nome = resolve_remote_path(self.batch_remote_name.get(), "")[1]
            esistenti = [nome_in_coda(h, nome) for h in self._batch_host_list()
                         if os.path.exists(os.path.join(dest, nome_in_coda(h, nome)))]
            if esistenti and not messagebox.askyesno(
                    tr("File esistenti"),
                    tr("In {cartella} ci sono gia' {quanti} file con il nome che avrebbero quelli "
                       "scaricati (per esempio {esempio}).\n\nLi sovrascrivo?").format(
                        cartella=dest, quanti=len(esistenti), esempio=esistenti[0])):
                return False
        return True

    def _start_batch(self):
        if self._closing or self._batch_running:
            return
        if self._busy:
            messagebox.showinfo(tr("Trasferimento in corso"),
                                tr("E' in corso un trasferimento su singolo dispositivo: "
                                   "attendi che finisca oppure annullalo."))
            return
        if not self._validate_batch():
            return
        self._batch_running = True
        self._batch_stop = False
        self.batch_start_btn.configure(state="disabled")
        self.batch_stop_btn.configure(state="normal")
        for item in self.batch_tree.get_children():
            self.batch_tree.delete(item)
        self._set_batch_progress(0.0)

        ctx = Ctx(self, host="")   # snapshot sul main thread
        ctx.operation = self.batch_operation.get()
        ctx.upload_file = self.batch_file.get().strip()
        ctx.upload_as = self.batch_as.get().strip()
        ctx.download_name = self.batch_remote_name.get().strip()
        ctx.download_dir = self.batch_dir.get().strip()
        ctx.auto_scp = self.batch_auto_scp.get()
        ctx.auto_aaa = self.batch_auto_aaa.get()
        ctx.restore = self.batch_restore.get()
        ctx.continue_on_error = self.batch_continue.get()
        ctx.hosts = self._batch_host_list()
        self._op_thread = threading.Thread(target=self._run_batch, args=(ctx,), daemon=True)
        self._op_thread.start()

    def _stop_batch(self):
        self._batch_stop = True
        worker = self.worker       # letto una volta: il thread puo' azzerarlo intanto
        if worker:
            worker.cancel()
        self.log(tr("Interruzione richiesta: annullo il trasferimento in corso e salto "
                    "gli apparati rimanenti."))

    def _set_batch_progress(self, pct):
        """Avanzamento della coda: barra nella scheda e icona nella barra
        delle applicazioni. Qui il pct conta i dispositivi finiti, non i byte."""
        self.batch_progress_var.set(pct)
        self.barra.avanzamento(pct)

    def _fine_coda(self, ok_count, total, avvisi=0):
        """Chiusura della coda: stato, pulsanti e icona.

        L'icona resta rossa se anche un solo dispositivo non e' andato a buon
        fine, coda interrotta compresa: chi guarda solo la barra deve capire
        che c'e' qualcosa da controllare nel Riepilogo. Gialla se non ci sono
        errori ma qualche riga e' in ATTENZIONE; verde solo se tutto e' OK.
        """
        testo = tr("Terminato: {ok}/{totale} completati").format(ok=ok_count, totale=total)
        if avvisi:
            testo += tr(", {avvisi} da controllare").format(avvisi=avvisi)
        self.batch_status_var.set(testo)
        self.batch_start_btn.configure(state="normal")
        self.batch_stop_btn.configure(state="disabled")
        if total and ok_count == total:
            self.barra.avanzamento(100.0)
        elif total and ok_count + avvisi == total:
            self.barra.avviso()
        else:
            self.barra.errore()

    def _batch_row(self, host, esito, dettaglio, tag):
        for item in self.batch_tree.get_children():
            if self.batch_tree.item(item, "values")[0] == host:
                self.batch_tree.item(item, values=(host, esito, dettaglio), tags=(tag,))
                return
        self.batch_tree.insert("", tk.END, values=(host, esito, dettaglio), tags=(tag,))

    def _run_batch(self, ctx: Ctx):
        hosts = ctx.hosts
        total = len(hosts)
        ok_count = 0
        avvisi = 0
        self.log(tr("=== Coda avviata su {totale} dispositivi ===").format(totale=total))

        for idx, host in enumerate(hosts, 1):
            if self._batch_stop:
                self.log(tr("=== Coda interrotta dall'utente ==="))
                for remaining in hosts[idx - 1:]:
                    self.bridge.call(self._batch_row, remaining, tr("saltato"), tr("coda interrotta"), "err")
                break

            self.bridge.call(self._batch_row, host, tr("in corso"), "", "run")
            self.bridge.call(self.batch_status_var.set, f"[{idx}/{total}] {host}")
            stato, detail = self._process_host(ctx.with_host(host))
            ok_count += stato == "OK"
            avvisi += stato == "ATTENZIONE"
            tag = {"OK": "ok", "ATTENZIONE": "warn"}.get(stato, "err")
            # Lo stato si traduce solo a video: qui sopra e' un valore da confrontare.
            self.bridge.call(self._batch_row, host, tr(stato), detail, tag)
            self.bridge.call(self._set_batch_progress, idx / total * 100)

            if stato == "ERRORE" and not ctx.continue_on_error:
                self.log(tr("=== Coda fermata al primo errore ==="))
                for remaining in hosts[idx:]:
                    self.bridge.call(self._batch_row, remaining, tr("saltato"), tr("coda fermata"), "err")
                break

        da_controllare = tr(", {avvisi} da controllare").format(avvisi=avvisi) if avvisi else ""
        self.log(tr("=== Coda terminata: {ok}/{totale} completati{avvisi} ===").format(
            ok=ok_count, totale=total, avvisi=da_controllare))
        self._batch_running = False
        self.bridge.call(self._fine_coda, ok_count, total, avvisi)

    def _process_host(self, ctx: Ctx):
        """Elabora un dispositivo della coda. Restituisce (stato, dettaglio), con
        stato "OK", "ATTENZIONE" (il file e' passato, ma qualcosa resta da
        controllare: checksum non verificato, ripristino non riuscito, conferma
        finale mancante) o "ERRORE".

        Il ripristino sta qui e non dentro _trasferisci_host: deve girare anche
        quando il trasferimento fallisce, e il suo esito deve poter cambiare
        quello della riga. Fino alla 5.2.5 stava in un finally, che il valore
        restituito non lo puo' cambiare: un ripristino fallito lasciava la riga
        su OK e l'avviso solo nel log.
        """
        log = lambda m: self.log(m, ctx.host)
        applied = []        # comandi scritti sull'apparato, da togliere comunque
        try:
            stato, dettaglio = self._trasferisci_host(ctx, applied)
        finally:
            ripristinato = restore_config(ctx, comandi_ripristino(ctx, applied, log), log)
        if not ripristinato:
            dettaglio += tr(" — ripristino della configurazione FALLITO")
            if stato == "OK":
                stato = "ATTENZIONE"
        return stato, dettaglio

    def _trasferisci_host(self, ctx: Ctx, applied):
        """Il lavoro su un dispositivo della coda, ripristino escluso (lo fa
        _process_host). `applied` si riempie con i comandi scritti a bordo."""
        host = ctx.host
        cmds = ctx.cmds
        is_upload = ctx.operation == "upload"
        log = lambda m: self.log(m, host)
        # Nessun dialogo in modalita' coda: le risposte arrivano dalle checkbox.
        decide = lambda title, _msg: (ctx.auto_scp if "SCP" in title else ctx.auto_aaa)

        session = None
        worker = None
        parziale = None     # upload partito e non finito: file incompleto a bordo
        if is_upload:
            wanted = ctx.upload_as or os.path.basename(ctx.upload_file)
            remote_path, _ = resolve_remote_path(wanted, ctx.fs)
        else:
            remote_path, local_name = resolve_remote_path(ctx.download_name, ctx.fs)
            local_path = os.path.join(ctx.download_dir, nome_in_coda(host, local_name))

        try:
            if cmds["cli"]:
                session = DeviceSession(ctx, log, decide)
                session.connect()
                applied += session.ensure_scp()
                applied += session.ensure_aaa()

                if is_upload:
                    needed = os.path.getsize(ctx.upload_file)
                    # sul filesystem dove il file finira', che "Nome remoto"
                    # puo' indicare diverso da quello del campo File system
                    _, _, free = session.listing(altro_filesystem(remote_path, ctx.fs))
                    if free is None:
                        log(tr("• Spazio libero non riportato dall'apparato: controllo saltato."))
                    elif needed > free:
                        return "ERRORE", tr("spazio insufficiente: liberi {liberi}, necessari {necessari}").format(
                            liberi=human_size(free), necessari=human_size(needed))

                session.close()
                session = None

            worker = TransferWorker(
                host, ctx.username, ctx.password, ctx.buff, ctx.timeout, log,
                lambda pct, text: self.bridge.call(self.batch_status_var.set, f"{host} — {text}"),
            )
            self.worker = worker      # per il pulsante Ferma
            if self._batch_stop:
                # "Ferma" premuto mentre si parlava con la CLI: il worker non
                # c'era ancora e il pulsante non aveva niente da annullare.
                # Il trasferimento non deve nemmeno partire. Il controllo sta
                # DOPO l'assegnazione: premuto da qui in poi, Ferma trova il
                # worker e lo annulla lui.
                raise InterruptedError(tr("coda fermata"))
            worker.connect()

            if is_upload:
                parziale = remote_path
                worker.upload(ctx.upload_file, remote_path)
                parziale = None
            else:
                worker.download(remote_path, local_path)

            if not ctx.verify:
                if worker.senza_conferma:
                    return "ATTENZIONE", tr("completato senza conferma finale dell'apparato")
                return "OK", tr("completato")

            # In upload il checksum lo chiede la sessione CLI, e le due non
            # stanno mai aperte insieme: prima si chiude il canale SCP.
            worker.disconnect()
            worker = None
            self.worker = None
            if not is_upload:
                # In download si controlla la copia arrivata sul PC.
                try:
                    esito, dettaglio = verifica_locale(local_path, ctx.verify_hash,
                                                       ctx.verify_algo, log)
                except OSError as e:
                    log(tr("⚠ Verifica del checksum non riuscita: {errore}").format(errore=friendly_error(e)))
                    return "ATTENZIONE", tr("completato, checksum non verificato")
            elif not cmds["cli"]:
                log(tr("• Verifica del checksum non possibile: modalita' senza sessione CLI."))
                return "ATTENZIONE", tr("completato, checksum non verificato")
            else:
                try:
                    session = DeviceSession(ctx, log, decide)
                    session.connect()
                    esito, dettaglio = session.verifica(remote_path, ctx.verify_hash, ctx.verify_algo)
                except Exception as e:
                    # Il file e' passato: a non riuscire e' stata la verifica.
                    # Dirlo nel Riepilogo senza spacciarlo per un trasferimento
                    # fallito, che sarebbe falso, ne' per uno verificato.
                    log(tr("⚠ Verifica del checksum non riuscita: {errore}").format(errore=friendly_error(e)))
                    return "ATTENZIONE", tr("completato, checksum non verificato")

            if esito is False:
                return "ERRORE", dettaglio
            if esito is None:
                # "Non lo so" non e' un OK: fino alla 5.2.5 la riga era verde.
                return "ATTENZIONE", tr("completato — {dettaglio}").format(dettaglio=dettaglio)
            return "OK", tr("completato — {dettaglio}").format(dettaglio=dettaglio)

        except InterruptedError:
            dettaglio = tr("annullato dall'utente")
        except Exception as e:
            dettaglio = friendly_error(e)
        finally:
            if worker:
                if not worker.file_accettato:
                    parziale = None     # rifiutato prima del file: vedi _run_transfer
                worker.disconnect()
            self.worker = None
            if session:
                session.close()
        # Qui si arriva solo da un trasferimento fallito o annullato.
        if parziale:
            log(tr("⚠ Sull'apparato puo' essere rimasto un file incompleto, "
                   "da togliere a mano: {percorso}").format(percorso=parziale))
            dettaglio += tr(" — possibile file incompleto a bordo: {percorso}").format(percorso=parziale)
        return "ERRORE", dettaglio

    # ===================================================================
    # Sfoglia / toggle
    # ===================================================================
    def _toggle_operation(self):
        # In download la lista dei file remoti prende lo spazio verticale
        # disponibile; in upload non c'e' nulla da far crescere, quindi il
        # riquadro torna alto quanto basta e lo spazio va al log.
        if self.operation.get() == "upload":
            self.download_frame.pack_forget()
            self.upload_frame.pack(fill="x")
            self.single_op.pack_configure(fill="x", expand=False)
            self.single_op_body.pack_configure(fill="x", expand=False)
        else:
            self.upload_frame.pack_forget()
            self.download_frame.pack(fill="both", expand=True)
            self.single_op.pack_configure(fill="both", expand=True)
            self.single_op_body.pack_configure(fill="both", expand=True)
        self._sync_pane_weights()

    def _sync_pane_weights(self, _event=None):
        """Decide chi si prende lo spazio quando la finestra viene allargata.

        In upload la scheda non ha nulla da far crescere: allargarla lascerebbe
        solo un buco, quindi quasi tutto lo spazio va al log. In download e in
        multi-dispositivo ci sono elenchi che ne approfittano.

        Il peso non scende mai a zero: servirebbe a evitare il buco, ma
        renderebbe la scheda rigida anche in riduzione, schiacciando il log
        a finestra piccola.
        """
        if not hasattr(self, "paned"):
            return
        try:
            corrente = self.notebook.nametowidget(self.notebook.select())
            cresce = corrente is self.tab_batch or self.operation.get() == "download"
            self.paned.pane(self.notebook, weight=2 if cresce else 1)
        except (tk.TclError, KeyError):
            pass

    def _toggle_batch_operation(self):
        if self.batch_operation.get() == "upload":
            self.batch_download_frame.pack_forget()
            self.batch_upload_frame.pack(fill="x")
        else:
            self.batch_upload_frame.pack_forget()
            self.batch_download_frame.pack(fill="x")

    # Le due schede sfogliano le stesse cose con le stesse finestre: cambia
    # solo la variabile in cui finisce il percorso.
    def _browse_file(self, var: tk.StringVar):
        path = filedialog.askopenfilename(title=tr("Seleziona il file da caricare"))
        if path:
            var.set(path)

    def _browse_dir(self, var: tk.StringVar):
        path = filedialog.askdirectory(title=tr("Cartella di destinazione"))
        if path:
            var.set(path)

    # ===================================================================
    # Finestre informative
    # ===================================================================
    def _finestra_testo(self, titolo, testo, larghezza=75, altezza=30,
                        link=None, ridimensionabile=False):
        """Finestra di sola lettura con testo monospaziato.

        Restituisce il Toplevel creato: cosi' i test possono aprirla e
        chiuderla senza doverla cercare fra i figli della finestra principale.
        """
        win = tk.Toplevel(self.root)
        win.title(titolo)
        win.transient(self.root)
        win.resizable(ridimensionabile, ridimensionabile)

        txt = scrolledtext.ScrolledText(win, width=larghezza, height=altezza,
                                        wrap="word", font=("Consolas", 9))
        txt.pack(padx=10, pady=10, fill="both", expand=True)
        txt.insert("1.0", testo)
        txt.configure(state="disabled")   # resta selezionabile e copiabile

        barra = ttk.Frame(win)
        barra.pack(pady=(0, 10))
        if link:
            ttk.Button(barra, text=tr("Apri il link nel browser"),
                       command=lambda: webbrowser.open(link)).pack(side="left", padx=(0, 6))
        ttk.Button(barra, text=tr("Chiudi"), command=win.destroy).pack(side="left")
        win.bind("<Escape>", lambda _e: win.destroy())

        try:
            win.grab_set()       # modale; fallisce se la finestra non e' visibile
        except tk.TclError:
            pass
        return win

    def _show_guida(self):
        """Mostra la guida, che nell'eseguibile non e' un file a parte."""
        testo = guida_text()
        if not testo.strip():
            messagebox.showinfo(
                tr("Info"),
                tr("Il file {nome} non e' stato trovato:\n{percorso}\n\n"
                   "Se stai usando l'eseguibile, ricompilalo: e' il .bat di "
                   "compilazione a includere la guida dentro l'exe.").format(
                    nome=tr(GUIDA_NAME), percorso=resource_path(tr(GUIDA_NAME))))
            return None
        return self._finestra_testo(intestazione(" - Info"), testo,
                                    larghezza=84, altezza=34, ridimensionabile=True)

    def _show_device_info(self):
        return self._finestra_testo("Device type", tr(DEVICE_TYPE_INFO),
                                    altezza=32, link=NETMIKO_PLATFORMS_URL)

    def _show_buffer_info(self):
        return self._finestra_testo(tr("Ottimizzazione SCP su Cisco"), tr(BUFFER_INFO))

    # ===================================================================
    # Chiusura
    # ===================================================================
    def _on_close(self):
        if self._closing:
            return

        in_corso = self._busy or self._batch_running
        if in_corso:
            if not messagebox.askyesno(tr("Operazione in corso"),
                                       tr("C'e' un'operazione in corso. Vuoi uscire comunque?")):
                return
            self._batch_stop = True
            self._annulla = True
            worker = self.worker
            if worker:
                worker.cancel()

        cleanup = self._cleanup_commands()
        if not in_corso and not cleanup and not self.session:
            self._destroy()
            return

        # Da qui la chiusura la fa un thread: aspetta che l'operazione si
        # fermi, ripristina, e solo alla fine chiude la finestra.
        self._closing = True
        if in_corso:
            self.log(tr("Uscita: aspetto che l'operazione in corso si fermi..."))
        if cleanup:
            self.log(tr("Ripristino della configurazione prima di uscire..."))
        threading.Thread(target=self._close_thread, daemon=True).start()

    def _close_thread(self):
        """Chiusura ordinata, su un thread perche' fa rete.

        L'operazione in corso va aspettata, non abbandonata: in coda e' nel
        finally di ogni apparato che la configurazione viene rimessa a posto,
        e uccidere il thread col processo lascerebbe a bordo dell'ultimo
        quello che il programma gli ha scritto. L'attesa ha un limite: un
        apparato che non risponde piu' non deve tenere aperta la finestra
        per sempre.
        """
        try:
            operazione = self._op_thread
            if operazione and operazione.is_alive():
                operazione.join(timeout=60)
            self._teardown_session()
        finally:
            self.bridge.call(self._destroy)

    def _destroy(self):
        self.bridge.stop()
        self.barra.chiudi()
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def run(self):
        self.root.mainloop()


# ---------------------------------------------------------------------------
# Traduzioni inglesi dei testi che passano da tr(), nell'ordine in cui
# compaiono nel sorgente. La chiave e' la frase italiana com'e' scritta nel
# codice, segnaposto compresi: cambiata la frase, va cambiata anche qui.
# test-logica trova sia le frasi senza traduzione sia le traduzioni rimaste
# senza frase.
# ---------------------------------------------------------------------------
INGLESE = {
    GUIDA_NAME: "GUIDE.txt",

    # -- verifica del checksum e hash incollato ------------------------------
    "Verifica del checksum {algo} sulla copia scaricata...":
        "Verifying the {algo} checksum of the downloaded copy...",
    "✔ Checksum {algo} verificato: la copia scaricata e' quella giusta.":
        "✔ {algo} checksum verified: the downloaded copy is the right one.",
    "checksum {algo} OK": "{algo} checksum OK",
    "✘ Checksum {algo} NON corrispondente: la copia scaricata e' diversa.":
        "✘ {algo} checksum does NOT match: the downloaded copy is different.",
    "    atteso:    {hash}": "    expected: {hash}",
    "    calcolato: {hash}": "    computed: {hash}",
    "checksum {algo} non corrispondente": "{algo} checksum mismatch",
    "Incolla l'hash che il vendor pubblica accanto al file, oppure togli la spunta della verifica.":
        "Paste the hash the vendor publishes next to the file, or untick the verification.",
    "Un hash contiene solo cifre e lettere dalla A alla F. Qui dentro c'e' anche: {caratteri}":
        "A hash contains only digits and the letters A to F. This one also contains: {caratteri}",
    "Un hash {algo} e' lungo {lunghezza} caratteri, questo ne ha {questo}.":
        "An {algo} hash is {lunghezza} characters long, this one has {questo}.",
    " Sembra un {altro}: cambia la tendina accanto alla spunta.":
        " It looks like an {altro}: change the drop-down next to the checkbox.",

    # -- errori tradotti per il tecnico -------------------------------------
    "Errore sul PC, non sul dispositivo ({errore}){dove}":
        "Error on the PC, not on the device ({errore}){dove}",
    "Autenticazione fallita: username, password o enable password errati.":
        "Authentication failed: wrong username, password or enable password.",
    "Timeout: il dispositivo non risponde. Verifica indirizzo, raggiungibilita' e che SSH sia attivo.":
        "Timeout: the device is not responding. Check the address, reachability and that SSH is enabled.",
    "Connessione rifiutata: SSH non e' in ascolto su quella porta.":
        "Connection refused: SSH is not listening on that port.",
    "Host irraggiungibile o nome non risolvibile.":
        "Host unreachable or name cannot be resolved.",
    "Il dispositivo risponde ma il 'Device type' selezionato non sembra corretto.":
        "The device responds, but the selected 'Device type' does not seem right.",
    "Privilege denied: sul dispositivo manca 'aaa authorization exec default local' "
    "oppure l'utente non ha privilegio 15.":
        "Privilege denied: the device is missing 'aaa authorization exec default local', "
        "or the user does not have privilege 15.",
    "File non trovato sul dispositivo: controlla nome e filesystem.":
        "File not found on the device: check the name and the file system.",
    "Spazio insufficiente sul filesystem del dispositivo.":
        "Not enough space on the device's file system.",
    "Connessione chiusa dal dispositivo: possibile limite di sessioni SSH contemporanee o timeout della vty.":
        "Connection closed by the device: possibly a limit on concurrent SSH sessions or a vty timeout.",

    # -- note e finestre informative ----------------------------------------
    TOOLTIP_IMPORTA_HOST: """File format: plain text, one host per line.

    # lines starting with # are comments
    10.0.0.1
    10.0.0.2
    sw-core-01.company.local

Empty lines and repeated hosts are ignored.
Each line is taken as a whole: no comma-separated columns.
Do NOT put username and password in the file: the fields above apply.
The imported content is added to what is already there, it does not replace it.""",
    TOOLTIP_HASH: """The hash the vendor publishes next to the file, on the page you
downloaded it from. Paste it here as it is: spaces and line breaks
are removed automatically.

On upload, once the transfer is over, the program passes it to the
device with 'verify /<algorithm>', and the device says whether the
file it holds really has that hash. On download the program computes
the hash itself, on the copy saved on the PC.

The algorithm in the drop-down must match the pasted hash:
md5 is 32 characters, sha512 is 128.""",
    DEVICE_TYPE_INFO: """DEVICE TYPE
===========

Tells netmiko how to talk to the device: which prompt to expect, how to
enter enable mode, which commands list the files. It has nothing to do
with the SCP transfer itself, which is the same on every platform.


WHAT IS IN THE DROP-DOWN
------------------------

  cisco_ios, cisco_xe, cisco_nxos, cisco_asa
      automatic check and enabling of the SCP server, file listing,
      configuration restore. On cisco_ios and cisco_xe also the check
      of the AAA authorization.

  huawei, huawei_vrpv8, hp_procurve, hp_comware, aruba_osswitch,
  juniper_junos, linux
      file listing and transfer, NO configuration commands: the SCP
      server must already be enabled. This is deliberate: sending an
      unverified command to a production device costs more than a
      skipped check.

  generic
      no CLI commands, only the SCP transfer.


FULL LIST OF DEVICE TYPES
-------------------------

The drop-down lists only the platforms tested with this program.
netmiko supports many more: for the full list go to

    {url}

The field is editable, so a device type from that list can be typed in
by hand. Note, though: a device type that is not in the drop-down is
handled as "generic", that is SCP transfer only, with no CLI commands
and no file listing.
""".format(url=NETMIKO_PLATFORMS_URL),
    BUFFER_INFO: """SCP SPEED TUNING
================

The "SCP buffer (KB)" field sets how much data the client sends in each
operation. The value must be equal to or lower than the SSH/TCP window
configured on the switch, otherwise it has no effect.


WHAT VALUE TO PUT IN THE BUFFER FIELD
-------------------------------------

  Switch config                             -> Buffer to set
  -----------------------------------------------------------------
  No change (factory default)               -> 128
  ip tcp window-size 65535                  ->  64
  ip ssh window-size 65535                  ->  64
    + ip tcp window-size 65535
  ip ssh bulk-mode 131072                   -> 128
  ip ssh bulk-mode 262144                   -> 256
  ip ssh bulk-mode 524288                   -> 512

  Rule: buffer <= switch window.
  When in doubt, 128 is fine in most cases.


HOW TO TUNE THE SWITCH SIDE
---------------------------

1) IOS-XE 17.2.1 and later (C9200, C9300, etc.)
   A single command, the most effective:

   switch(config)# ip ssh bulk-mode 131072

   Values: 131072 - 1073741824 (128 KB - 1 GB)
   From IOS-XE 17.10.1 it is enabled by default at 128 KB.

2) IOS-XE 16.6.1 - 17.2.0 and classic IOS 15.x
   Two paired commands (they must match):

   switch(config)# ip ssh window-size 65535
   switch(config)# ip tcp window-size 65535

   Default: ~4128 bytes. Raising them to 65535 helps noticeably.


HOW TO CHECK THE CURRENT CONFIG
-------------------------------

   switch# show run all | include tcp window
   switch# show run all | include ssh window
   switch# show run all | include ssh bulk


NOTE ON AAA AUTHORIZATION
-------------------------
SCP needs the switch to have:

   aaa new-model
   aaa authentication login default local
   aaa authorization exec default local
   username <user> privilege 15 secret <password>

Without "aaa authorization exec default local" SCP fails with
"Privilege denied".

The program checks for it during the test and offers to configure
"aaa authorization exec default local" automatically.
""",

    # -- log su file --------------------------------------------------------
    "⚠ Log su file interrotto ({errore}): da qui in poi le righe restano solo nella finestra.":
        "⚠ File logging stopped ({errore}): from now on lines stay only in the window.",

    # -- sessione CLI: SCP server, AAA, rimozione, verifica -----------------
    "✔ Connessione SSH OK, enable mode OK.": "✔ SSH connection OK, enable mode OK.",
    "✔ Connessione SSH OK.": "✔ SSH connection OK.",
    "• Verifica SCP server non disponibile su questa piattaforma: assicurati che sia attivo.":
        "• SCP server check not available on this platform: make sure it is enabled.",
    "✔ SCP server attivo.": "✔ SCP server enabled.",
    "⚠ SCP server NON attivo.": "⚠ SCP server NOT enabled.",
    "  Abilitazione automatica non supportata: configuralo a mano.":
        "  Automatic enabling not supported: configure it by hand.",
    "Il server SCP non e' attivo sul dispositivo.\nVuoi abilitarlo ora?":
        "The SCP server is not enabled on the device.\nEnable it now?",
    "✘ L'apparato ha rifiutato l'abilitazione dell'SCP server: {rifiuto}":
        "✘ The device refused to enable the SCP server: {rifiuto}",
    "✔ SCP server abilitato ({comandi}).": "✔ SCP server enabled ({comandi}).",
    "SCP server non abilitato: i trasferimenti probabilmente falliranno.":
        "SCP server not enabled: transfers will probably fail.",
    "⚠ 'aaa new-model' non configurato: SCP potrebbe dare 'Privilege denied'.":
        "⚠ 'aaa new-model' not configured: SCP may fail with 'Privilege denied'.",
    "  Da configurare a mano sull'apparato:": "  To be configured by hand on the device:",
    "⚠ 'aaa authorization exec' non configurato: necessario per SCP.":
        "⚠ 'aaa authorization exec' not configured: SCP needs it.",
    "SCP richiede '{comando}' per funzionare.\n\nVuoi applicarla ora?\n"
    "(Verra' rimossa alla disconnessione, se il ripristino e' attivo)":
        "SCP needs '{comando}' to work.\n\nApply it now?\n"
        "(It will be removed on disconnect, if restore is enabled)",
    "✘ L'apparato ha rifiutato '{comando}': {rifiuto}": "✘ The device refused '{comando}': {rifiuto}",
    "✔ AAA authorization configurata.": "✔ AAA authorization configured.",
    "AAA non configurata: SCP potrebbe dare 'Privilege denied'.":
        "AAA not configured: SCP may fail with 'Privilege denied'.",
    "• Rimozione automatica non supportata su questa piattaforma.":
        "• Automatic removal not supported on this platform.",
    "⚠ Rimozione fallita: {errore}": "⚠ Removal failed: {errore}",
    "⚠ Rimozione fallita, l'apparato risponde: {rifiuto}": "⚠ Removal failed, the device replies: {rifiuto}",
    "✔ Rimosso dal dispositivo: {percorso}": "✔ Removed from the device: {percorso}",
    "• Verifica del checksum saltata: nessun hash da confrontare.":
        "• Checksum verification skipped: no hash to compare.",
    "nessun hash da confrontare": "no hash to compare",
    "• Verifica del checksum non disponibile su questa piattaforma: "
    "il comando va dato a mano ({algo} atteso: {hash}).":
        "• Checksum verification not available on this platform: "
        "run the command by hand (expected {algo}: {hash}).",
    "checksum non verificabile su questa piattaforma": "checksum cannot be verified on this platform",
    "Verifica del checksum sull'apparato: {comando}": "Verifying the checksum on the device: {comando}",
    "  Su file grandi puo' volerci qualche minuto.": "  On large files this can take a few minutes.",
    "✔ Checksum {algo} verificato: il file a bordo e' quello giusto.":
        "✔ {algo} checksum verified: the file on the device is the right one.",
    "✘ Checksum {algo} NON corrispondente: il file a bordo e' diverso.":
        "✘ {algo} checksum does NOT match: the file on the device is different.",
    "    atteso:        {hash}": "    expected:  {hash}",
    "    sull'apparato: {hash}": "    on device: {hash}",
    "⚠ Esito della verifica non riconosciuto: il checksum resta da controllare. Risposta dell'apparato:":
        "⚠ Verification result not recognized: the checksum still needs checking. Device reply:",
    "esito della verifica non riconosciuto": "verification result not recognized",

    # -- ripristino della configurazione ------------------------------------
    "• Ripristino disattivato: sull'apparato resta quello che e' stato applicato ({comandi}).":
        "• Restore disabled: what was applied stays on the device ({comandi}).",
    "✘ Ripristino rifiutato dall'apparato: {rifiuto}": "✘ Restore refused by the device: {rifiuto}",
    "  ATTENZIONE: controlla sul dispositivo, potrebbero restare attive: {comandi}":
        "  WARNING: check the device, these may still be active: {comandi}",
    "✔ Configurazione ripristinata: {comandi}": "✔ Configuration restored: {comandi}",
    "⚠ Ripristino non riuscito (tentativo {tentativo}/{tentativi}), riprovo tra {attesa}s...":
        "⚠ Restore failed (attempt {tentativo}/{tentativi}), retrying in {attesa}s...",
    "✘ Ripristino fallito dopo {tentativi} tentativi: {errore}":
        "✘ Restore failed after {tentativi} attempts: {errore}",
    "  ATTENZIONE: sul dispositivo restano attive: {comandi}":
        "  WARNING: these are still active on the device: {comandi}",

    # -- trasferimento SCP --------------------------------------------------
    "Trasferimento annullato dall'utente": "Transfer cancelled by the user",
    "{file} — {inviati} / {totale} ({pct:.1f}%) — {velocita}/s — {tempo} rimanenti":
        "{file} — {inviati} / {totale} ({pct:.1f}%) — {velocita}/s — {tempo} left",
    "Connessione SCP a {host}...": "SCP connection to {host}...",
    "✔ Canale SCP aperto. Buffer: {kb} KB": "✔ SCP channel open. Buffer: {kb} KB",
    "⚠ Il dispositivo ha chiuso la sessione a fine trasferimento "
    "({errore}): i dati risultano trasferiti per intero.":
        "⚠ The device closed the session at the end of the transfer "
        "({errore}): all the data was transferred.",
    "  Manca la conferma finale dell'apparato: per esserne certi serve la verifica del checksum.":
        "  The device's final confirmation is missing: only the checksum verification can make sure.",
    " (senza conferma finale dell'apparato)": " (without the device's final confirmation)",
    "✔ Upload completato{nota}: {percorso} in {tempo} ({velocita}/s)":
        "✔ Upload complete{nota}: {percorso} in {tempo} ({velocita}/s)",
    "Il file scaricato risulta assente.": "The downloaded file is missing.",
    "✔ Download completato: {percorso} ({dimensione}) in {tempo} ({velocita}/s)":
        "✔ Download complete: {percorso} ({dimensione}) in {tempo} ({velocita}/s)",
    "• File locale parziale rimosso.": "• Partial local file removed.",
    "⚠ File locale parziale non rimosso: {percorso}": "⚠ Partial local file not removed: {percorso}",

    # -- finestra: avvio e scritte fisse -------------------------------------
    "Pronto": "Ready",
    " pronto.": " ready.",
    "Log su file: {percorso}": "Log file: {percorso}",
    "⚠ Log su file non disponibile ({cartella}): le righe restano solo nella finestra.":
        "⚠ File logging not available ({cartella}): lines stay only in the window.",
    "  Dettaglio: {errore}": "  Detail: {errore}",
    "✘ Errore interno nella finestra:\n{dettaglio}": "✘ Internal error in the window:\n{dettaglio}",
    "  Singolo dispositivo  ": "  Single device  ",
    "  Multi-dispositivo  ": "  Multi-device  ",
    "Log": "Log",
    "Credenziali e parametri": "Credentials and parameters",
    "Profilo:": "Profile:",
    "Salva": "Save",
    "Elimina": "Delete",
    "(le password non vengono salvate)": "(passwords are not saved)",
    "Username:": "Username:",
    "Password:": "Password:",
    "Enable PW:": "Enable PW:",
    "Device type:": "Device type:",
    "File system:": "File system:",
    "Buffer SCP (KB):": "SCP buffer (KB):",
    "Timeout (s):": "Timeout (s):",
    "Host:": "Host:",
    "🔌  Test connessione": "🔌  Test connection",
    "Disconnetti": "Disconnect",
    "Operazione": "Operation",
    "Upload": "Upload",
    "Download": "Download",
    "Ripristina configurazione alla disconnessione": "Restore configuration on disconnect",
    "File locale:": "Local file:",
    "Sfoglia...": "Browse...",
    "Nome remoto:": "Remote name:",
    "(vuoto = stesso nome del file locale)": "(empty = same name as the local file)",
    "File sul dispositivo:": "Files on the device:",
    "Aggiorna elenco": "Refresh list",
    "Nome": "Name",
    "Dimensione": "Size",
    "Data": "Date",
    "File remoto:": "Remote file:",
    "Salva in:": "Save to:",
    "Verifica il checksum": "Verify the checksum",
    "Hash atteso:": "Expected hash:",
    "Progresso": "Progress",
    "▶  Avvia": "▶  Start",
    "✕  Annulla": "✕  Cancel",
    "Dispositivi (uno per riga)": "Devices (one per line)",
    "Importa da file...": "Import from file...",
    "Svuota": "Clear",
    "Opzioni": "Options",
    "Abilita SCP server se assente": "Enable the SCP server if missing",
    "Applica AAA authorization se assente": "Apply AAA authorization if missing",
    "Ripristina la configurazione a fine trasferimento": "Restore the configuration after the transfer",
    "Prosegui con gli altri dispositivi in caso di errore": "Carry on with the other devices on error",
    "I file vengono salvati come <host>_<nomefile>.": "Files are saved as <host>_<filename>.",
    "▶  Avvia coda": "▶  Start queue",
    "✕  Ferma": "✕  Stop",
    "Riepilogo": "Summary",
    "Host": "Host",
    "Esito": "Result",
    "Dettaglio": "Detail",
    "Pulisci": "Clear",
    "Apri cartella log": "Open log folder",
    "ℹ  Info": "ℹ  Info",
    "Automatica": "Automatic",
    "Lingua:": "Language:",

    # -- log, lingua e profili -----------------------------------------------
    "Il log su file non e' disponibile.": "The log file is not available.",
    "Cartella log:\n{cartella}": "Log folder:\n{cartella}",
    "Impossibile scrivere in {file}": "Cannot write to {file}",
    "Lingua": "Language",
    "La nuova lingua vale dal prossimo avvio del programma.":
        "The new language takes effect the next time the program starts.",
    "Profilo caricato: {nome}": "Profile loaded: {nome}",
    "Profilo": "Profile",
    "Indica un nome profilo (o compila il campo Host).": "Enter a profile name (or fill in the Host field).",
    "Il profilo '{nome}' esiste gia'.\n\nLo sovrascrivo con i valori attuali?":
        "The profile '{nome}' already exists.\n\nOverwrite it with the current values?",
    "Profilo salvato: {nome}  ({file})": "Profile saved: {nome}  ({file})",
    "Eliminare il profilo '{nome}'?": "Delete the profile '{nome}'?",
    "Profilo eliminato: {nome}": "Profile deleted: {nome}",

    # -- device type, test connessione, sessione ------------------------------
    "Generico (solo SCP, nessun comando CLI)": "Generic (SCP only, no CLI commands)",
    "Modalita' generica: nessun comando CLI, nessuna verifica, solo trasferimento SCP.":
        "Generic mode: no CLI commands, no checks, SCP transfer only.",
    "{piattaforma}: verifica e abilitazione automatica dell'SCP server non disponibili "
    "— assicurati che sia gia' attivo.":
        "{piattaforma}: automatic SCP server check and enabling not available "
        "— make sure it is already enabled.",
    "{piattaforma}: verifica e abilitazione automatica dell'SCP server supportate.":
        "{piattaforma}: automatic SCP server check and enabling supported.",
    "⚠ Parametri modificati — ripeti il test": "⚠ Parameters changed — run the test again",
    "Campo mancante": "Missing field",
    "Il campo '{campo}' e' obbligatorio.": "The '{campo}' field is required.",
    "Connessione in corso...": "Connecting...",
    "Test connessione a {host}...": "Testing the connection to {host}...",
    "✔ SSH raggiungibile (modalita' generica, nessuna verifica CLI).":
        "✔ SSH reachable (generic mode, no CLI checks).",
    "✔ Connesso": "✔ Connected",
    "✘ Test fallito:": "✘ Test failed:",
    "✘ Connessione fallita": "✘ Connection failed",
    "Contenuto {fs}:\n{elenco}": "Contents of {fs}:\n{elenco}",
    "Spazio libero: {spazio}": "Free space: {spazio}",
    "Nessuna sessione attiva: esegui prima il test connessione.":
        "No active session: run the connection test first.",
    "Disconnesso": "Disconnected",
    "Sessione chiusa.": "Session closed.",

    # -- trasferimento su un dispositivo --------------------------------------
    "Verifica non disponibile": "Verification not available",
    "Su {piattaforma} il programma non sa chiedere il checksum all'apparato.\n\n"
    "Togli la spunta della verifica, oppure controllalo a mano a trasferimento finito.":
        "On {piattaforma} the program cannot ask the device for the checksum.\n\n"
        "Untick the verification, or check it by hand once the transfer is over.",
    "Hash da verificare": "Hash to check",
    "File mancante": "Missing file",
    "Seleziona un file locale valido.": "Select a valid local file.",
    "Indica il file remoto da scaricare.": "Enter the remote file to download.",
    "Seleziona la cartella di destinazione.": "Select the destination folder.",
    "Cartella non valida": "Invalid folder",
    "La cartella non esiste:\n{cartella}": "The folder does not exist:\n{cartella}",
    "Cartella non scrivibile": "Folder not writable",
    "Non hai permessi di scrittura su:\n{cartella}": "You do not have write permission on:\n{cartella}",
    "Coda in corso": "Queue running",
    "E' in corso un'elaborazione multi-dispositivo: attendi che finisca oppure fermala.":
        "A multi-device run is in progress: wait for it to finish or stop it.",
    "Test richiesto": "Test required",
    "Esegui prima il test connessione.": "Run the connection test first.",
    "In corso...": "In progress...",
    "Annullamento richiesto...": "Cancellation requested...",
    "File esistente": "File exists",
    "Il file esiste gia':\n{percorso}\n\nLo sovrascrivo?": "The file already exists:\n{percorso}\n\nOverwrite it?",
    "Download annullato dall'utente.": "Download cancelled by the user.",
    "• Spazio libero non riportato dall'apparato: controllo saltato.":
        "• The device does not report its free space: check skipped.",
    "✘ Spazio insufficiente: liberi {liberi}, necessari {necessari}.":
        "✘ Not enough space: {liberi} free, {necessari} needed.",
    "Spazio insufficiente": "Not enough space",
    "Sul dispositivo risultano liberi {liberi} ma servono {necessari}.\n\nProcedo comunque?":
        "The device reports {liberi} free but {necessari} are needed.\n\nGo ahead anyway?",
    "Trasferimento annullato: spazio insufficiente.": "Transfer cancelled: not enough space.",
    "✔ Spazio sufficiente: liberi {liberi}, necessari {necessari}.":
        "✔ Enough space: {liberi} free, {necessari} needed.",
    "Chiudo la sessione CLI per liberare il canale SSH...": "Closing the CLI session to free the SSH channel...",
    "annullato prima di partire": "cancelled before starting",
    "⚠ Completato senza conferma finale dell'apparato": "⚠ Completed without the device's final confirmation",
    "Completato": "Completed",
    "Trasferimento annullato.": "Transfer cancelled.",
    "Annullato": "Cancelled",
    "Errore": "Error",
    "⚠ Uscita a trasferimento interrotto: sull'apparato puo' essere rimasto un file incompleto, {percorso}":
        "⚠ Exiting with the transfer interrupted: an incomplete file may be left on the device, {percorso}",
    "⚠ Sull'apparato puo' essere rimasto un file incompleto, da togliere a mano: {percorso}":
        "⚠ An incomplete file may be left on the device, to be removed by hand: {percorso}",
    "Riapro la sessione CLI...": "Reopening the CLI session...",
    "⚠ Sull'apparato puo' essere rimasto un file incompleto: {percorso}. "
    "Su questa piattaforma il programma non sa cancellarlo: va tolto a mano.":
        "⚠ An incomplete file may be left on the device: {percorso}. "
        "On this platform the program cannot delete it: remove it by hand.",
    "File parziale": "Partial file",
    "Sul dispositivo potrebbe essere rimasto un file incompleto:\n{percorso}\n\nLo rimuovo?":
        "An incomplete file may be left on the device:\n{percorso}\n\nRemove it?",
    "⚠ Sessione CLI non riaperta:": "⚠ CLI session not reopened:",
    "  Le modifiche di configurazione applicate restano attive: "
    "usa 'Test connessione' e poi 'Disconnetti' per rimuoverle.":
        "  The configuration changes applied are still active: "
        "use 'Test connection' and then 'Disconnect' to remove them.",
    "⚠ Completato — checksum non verificato": "⚠ Completed — checksum not verified",
    "⚠ Checksum non verificato: la sessione CLI non e' disponibile.":
        "⚠ Checksum not verified: the CLI session is not available.",
    "⚠ Verifica del checksum non riuscita:": "⚠ Checksum verification failed:",
    "Trasferito, ma il checksum NON corrisponde": "Transferred, but the checksum does NOT match",
    "⚠ Completato — {dettaglio}": "⚠ Completed — {dettaglio}",
    "Completato — {dettaglio}": "Completed — {dettaglio}",
    "✔ Connesso — pronto per un altro trasferimento": "✔ Connected — ready for another transfer",
    "⚠ Ripeti il test connessione": "⚠ Run the connection test again",

    # -- coda multi-dispositivo ------------------------------------------------
    "Importa elenco host": "Import host list",
    "File di testo": "Text files",
    "Tutti i file": "All files",
    "Importazione": "Import",
    "Impossibile leggere il file:\n{errore}": "Cannot read the file:\n{errore}",
    "Elenco host importato da {file}": "Host list imported from {file}",
    "Nessun dispositivo": "No devices",
    "Inserisci almeno un host.": "Enter at least one host.",
    "Credenziali": "Credentials",
    "Username e password sono obbligatori.": "Username and password are required.",
    "Seleziona una cartella di destinazione valida.": "Select a valid destination folder.",
    "File esistenti": "Existing files",
    "In {cartella} ci sono gia' {quanti} file con il nome che avrebbero quelli scaricati "
    "(per esempio {esempio}).\n\nLi sovrascrivo?":
        "{cartella} already holds {quanti} files with the names the downloaded ones "
        "would get (for example {esempio}).\n\nOverwrite them?",
    "Trasferimento in corso": "Transfer in progress",
    "E' in corso un trasferimento su singolo dispositivo: attendi che finisca oppure annullalo.":
        "A single-device transfer is in progress: wait for it to finish or cancel it.",
    "Interruzione richiesta: annullo il trasferimento in corso e salto gli apparati rimanenti.":
        "Stop requested: cancelling the current transfer and skipping the remaining devices.",
    "Terminato: {ok}/{totale} completati": "Finished: {ok}/{totale} completed",
    ", {avvisi} da controllare": ", {avvisi} to check",
    "=== Coda avviata su {totale} dispositivi ===": "=== Queue started on {totale} devices ===",
    "=== Coda interrotta dall'utente ===": "=== Queue interrupted by the user ===",
    "saltato": "skipped",
    "coda interrotta": "queue interrupted",
    "in corso": "running",
    "ATTENZIONE": "WARNING",
    "ERRORE": "ERROR",
    "=== Coda fermata al primo errore ===": "=== Queue stopped at the first error ===",
    "coda fermata": "queue stopped",
    "=== Coda terminata: {ok}/{totale} completati{avvisi} ===":
        "=== Queue finished: {ok}/{totale} completed{avvisi} ===",
    " — ripristino della configurazione FALLITO": " — configuration restore FAILED",
    "spazio insufficiente: liberi {liberi}, necessari {necessari}":
        "not enough space: {liberi} free, {necessari} needed",
    "completato senza conferma finale dell'apparato": "completed without the device's final confirmation",
    "completato": "completed",
    "⚠ Verifica del checksum non riuscita: {errore}": "⚠ Checksum verification failed: {errore}",
    "completato, checksum non verificato": "completed, checksum not verified",
    "• Verifica del checksum non possibile: modalita' senza sessione CLI.":
        "• Checksum verification not possible: mode without a CLI session.",
    "completato — {dettaglio}": "completed — {dettaglio}",
    "annullato dall'utente": "cancelled by the user",
    " — possibile file incompleto a bordo: {percorso}": " — possible incomplete file on the device: {percorso}",

    # -- sfoglia, finestre informative, uscita ----------------------------------
    "Seleziona il file da caricare": "Select the file to upload",
    "Cartella di destinazione": "Destination folder",
    "Apri il link nel browser": "Open the link in the browser",
    "Chiudi": "Close",
    "Info": "Info",
    "Il file {nome} non e' stato trovato:\n{percorso}\n\n"
    "Se stai usando l'eseguibile, ricompilalo: e' il .bat di compilazione a includere la guida dentro l'exe.":
        "The file {nome} was not found:\n{percorso}\n\n"
        "If you are using the executable, rebuild it: the build .bat is what puts the guide inside the exe.",
    "Ottimizzazione SCP su Cisco": "SCP tuning on Cisco",
    "Operazione in corso": "Operation in progress",
    "C'e' un'operazione in corso. Vuoi uscire comunque?": "An operation is in progress. Exit anyway?",
    "Uscita: aspetto che l'operazione in corso si fermi...": "Exiting: waiting for the current operation to stop...",
    "Ripristino della configurazione prima di uscire...": "Restoring the configuration before exiting...",
}


# ---------------------------------------------------------------------------
# Self test delle funzioni pure (nessuna GUI, nessuna rete)
# ---------------------------------------------------------------------------
def selftest() -> int:
    failures = []

    def check(label, got, expected):
        if got != expected:
            failures.append(f"{label}: atteso {expected!r}, ottenuto {got!r}")

    # resolve_remote_path
    check("nome semplice", resolve_remote_path("img.bin", "flash:/"), ("flash:/img.bin", "img.bin"))
    check("prefisso gia' presente", resolve_remote_path("flash:img.bin", "flash:/"), ("flash:img.bin", "img.bin"))
    check("sottocartella", resolve_remote_path("flash:/sub/img.bin", "flash:/"), ("flash:/sub/img.bin", "img.bin"))
    check("percorso unix", resolve_remote_path("/var/tmp/x.tgz", "/tmp/"), ("/var/tmp/x.tgz", "x.tgz"))
    check("spazi e virgolette", resolve_remote_path('  "img.bin" ', "flash:/"), ("flash:/img.bin", "img.bin"))
    check("traversal", resolve_remote_path("../../etc/passwd", "flash:/")[1], "passwd")

    # safe_local_name
    check("nome illegale", safe_local_name('a<b>c.bin'), "a_b_c.bin")
    check("solo punti", safe_local_name(".."), "download.bin")
    check("backslash", safe_local_name(r"C:\temp\file.bin"), "file.bin")
    # Nomi che Windows riserva ai dispositivi: scaricato cosi', "nul" finiva
    # nel nulla invece che su disco.
    check("nome riservato", safe_local_name("NUL"), "_NUL")
    check("nome riservato con estensione", safe_local_name("con.txt"), "_con.txt")
    check("nome riservato in minuscolo", safe_local_name("com1.log"), "_com1.log")
    check("nome che lo contiene soltanto", safe_local_name("console.txt"), "console.txt")
    # punti e spazi in fondo Windows li toglie da solo: il controllo sul file
    # esistente guarderebbe un nome diverso da quello creato
    check("punto finale", safe_local_name("img.bin."), "img.bin")

    # nome dei file scaricati in coda: uno per apparato nella stessa cartella
    check("nome in coda", nome_in_coda("10.0.0.1", "img.bin"), "10.0.0.1_img.bin")
    check("nome in coda, IPv6", nome_in_coda("fe80::1", "img.bin"), "fe80__1_img.bin")

    # filesystem su cui finisce il file, per il controllo dello spazio
    check("stesso filesystem", altro_filesystem("flash:/img.bin", "flash:/"), None)
    check("filesystem scritto nel nome", altro_filesystem("usbflash0:img.bin", "flash:/"), "usbflash0:")
    check("flash: non e' bootflash:", altro_filesystem("flash:img.bin", "bootflash:/"), "flash:")
    check("percorso unix", altro_filesystem("/var/tmp/x.tgz", "/tmp/"), None)

    # Risposte con cui gli apparati rifiutano un comando. send_config_set non
    # solleva niente: senza questo controllo "% Invalid input" diventava
    # "✔ abilitato", e un ripristino rifiutato "✔ ripristinata".
    for rifiuto in ("% Invalid input detected at '^' marker.",
                    "% Incomplete command.",
                    '% Ambiguous command:  "ip scp"',
                    "ERROR: % Invalid input detected at '^' marker.",
                    "Syntax error while parsing 'feature scp-serve'",
                    "Command authorization failed.",
                    "%Error deleting flash:/x.bin (No such file or directory)",
                    "rm: cannot remove '/tmp/x': Permission denied"):
        check(f"rifiuto riconosciuto: {rifiuto}", bool(errore_cli(rifiuto)), True)
    for normale in ("Enter configuration commands, one per line.  End with CNTL/Z.\n"
                    "Switch(config)#ip scp server enable\nSwitch(config)#end\nSwitch#",
                    "*Mar  1 00:01:02: %SYS-5-CONFIG_I: Configured from console by admin on vty0",
                    ""):
        check(f"non e' un rifiuto: {normale[:30]!r}", errore_cli(normale), "")

    # parse_dir_output - formato Cisco
    cisco = """Directory of flash:/

    1  -rw-        4142  Aug 11 2025 10:00:00 +02:00  config.text
    2  drw-           0  Aug 10 2025 09:00:00 +02:00  sub_dir
    3  -rw-   112233445  Aug 09 2025 08:30:00 +02:00  c1000-universalk9.bin

2149355520 bytes total (1804251136 bytes free)
"""
    entries, free = parse_dir_output(cisco)
    check("cisco: n. file", len(entries), 2)
    check("cisco: primo nome", entries[0]["name"], "config.text")
    check("cisco: prima dimensione", entries[0]["size"], 4142)
    check("cisco: secondo nome", entries[1]["name"], "c1000-universalk9.bin")
    check("cisco: spazio libero", free, 1804251136)

    # parse_dir_output - formato ls -l
    ls = """total 12
-rw-r--r-- 1 root root  1234 Aug 11 10:00 file.txt
drwxr-xr-x 2 root root  4096 Aug 11 10:00 sottocartella
"""
    entries, free = parse_dir_output(ls)
    check("ls: n. file", len(entries), 1)
    check("ls: nome", entries[0]["name"], "file.txt")
    check("ls: dimensione", entries[0]["size"], 1234)
    check("ls: spazio libero", free, None)

    # parse_dir_output - formato NX-OS: niente indice ne' flag, le cartelle
    # si riconoscono dalla barra in fondo. Letto con la regola IOS la
    # "dimensione" era il giorno del mese, e le cartelle passavano per file.
    nxos = """       4096    Mar 13 15:15:41 2020  .rpmstore/
 1204573184    Feb 26 16:33:09 2020  nxos.9.3.4.bin
Usage for bootflash://sup-local
 3214209024 bytes used
 4386787328 bytes free
 7600996352 bytes total
"""
    entries, free = parse_dir_output(nxos)
    check("nxos: n. file", len(entries), 1)
    check("nxos: nome", entries[0]["name"], "nxos.9.3.4.bin")
    check("nxos: dimensione", entries[0]["size"], 1204573184)
    check("nxos: data", entries[0]["date"], "Feb 26 16:33:09 2020")
    check("nxos: spazio libero", free, 4386787328)

    # Huawei: formato IOS ma con le migliaia separate dalla virgola
    huawei = "    0  -rw-     34,451,213  Aug 11 2025 10:00:00   image.cc\n"
    check("huawei: dimensione con le virgole",
          [e["size"] for e in parse_dir_output(huawei)[0]], [34451213])

    check("dir vuoto", parse_dir_output(""), ([], None))

    # human_size / human_time
    check("size 0", human_size(0), "0 B")
    check("size 1KB", human_size(1024), "1.0 KB")
    check("size 1MB", human_size(1048576), "1.0 MB")
    check("size None", human_size(None), "—")
    check("time 90", human_time(90), "1:30")
    check("time 3661", human_time(3661), "1:01:01")
    check("time None", human_time(None), "—")
    check("time inf", human_time(float("inf")), "—")

    # coerenza della tabella comandi
    for name, c in DEVICE_COMMANDS.items():
        for key in ("label", "cli", "enable", "scp_check", "scp_marker", "scp_enable",
                    "scp_disable", "dir", "delete", "verify", "aaa", "fs_options"):
            if key not in c:
                failures.append(f"DEVICE_COMMANDS[{name}] manca la chiave '{key}'")
        if c["scp_enable"] and not c["scp_disable"]:
            failures.append(f"DEVICE_COMMANDS[{name}]: scp_enable senza scp_disable")
        if c["scp_enable"] and not c["scp_marker"]:
            failures.append(f"DEVICE_COMMANDS[{name}]: scp_enable senza scp_marker")

    # comandi di ripristino: quello che il programma toglie dall'apparato.
    # Vale per tutte e due le modalita', ed e' la parte che tocca davvero la
    # configurazione di un apparato in produzione.
    class _CtxFinto:
        def __init__(self, piattaforma, restore):
            self.cmds = DEVICE_COMMANDS[piattaforma]
            self.restore = restore

    ios_si = _CtxFinto("cisco_ios", True)
    ios_no = _CtxFinto("cisco_ios", False)
    scp_e_aaa = ["ip scp server enable", AAA_AUTHZ_CMD]
    check("ripristino: scp + aaa", comandi_ripristino(ios_si, scp_e_aaa),
          ["no ip scp server enable", f"no {AAA_AUTHZ_CMD}"])
    check("ripristino: solo scp", comandi_ripristino(ios_si, ["ip scp server enable"]),
          ["no ip scp server enable"])
    check("ripristino: solo aaa", comandi_ripristino(ios_si, [AAA_AUTHZ_CMD]),
          [f"no {AAA_AUTHZ_CMD}"])
    # Spunta tolta: non si tocca niente, AAA compresa. E' la regola per cui le
    # due modalita' avevano preso strade diverse.
    check("ripristino: spunta tolta", comandi_ripristino(ios_no, scp_e_aaa), [])
    check("ripristino: niente da annullare", comandi_ripristino(ios_si, []), [])
    check("ripristino: senza sessione", comandi_ripristino(None, scp_e_aaa), [])
    check("ripristino: piattaforma non configurabile",
          comandi_ripristino(_CtxFinto("juniper_junos", True), scp_e_aaa),
          [f"no {AAA_AUTHZ_CMD}"])

    # comandi di verifica: devono nominare solo i segnaposto che il programma
    # sa riempire, altrimenti il format esplode con l'apparato gia' in linea.
    for name, c in DEVICE_COMMANDS.items():
        if not c["verify"]:
            continue
        try:
            c["verify"].format(path="flash:x.bin", algo="md5", hash="0" * 32)
        except (KeyError, IndexError) as e:
            failures.append(f"DEVICE_COMMANDS[{name}]: comando verify con segnaposto ignoto ({e})")

    # Lettura del responso della verifica. E' la parte che decide se un file a
    # bordo di un apparato e' integro: un "si'" sbagliato qui vale meno di
    # niente, perche' toglie anche il dubbio.
    md5_ok = "d41d8cd98f00b204e9800998ecf8427e"
    md5_altro = "0123456789abcdef0123456789abcdef"
    check("verifica: IOS conferma",
          esito_verifica(f"Verified (flash:x.bin) = {md5_ok}", md5_ok), (True, md5_ok))
    check("verifica: IOS smentisce, su piu' righe",
          esito_verifica(f"%Error verifying flash:x.bin\nComputed signature = {md5_altro}\n"
                         f"Submitted signature = {md5_ok}\n", md5_ok), (False, md5_altro))
    check("verifica: IOS smentisce, su una riga sola",
          esito_verifica(f"%Error verifying flash:x.bin (Computed signature = {md5_altro}, "
                         f"Submitted signature = {md5_ok})", md5_ok), (False, md5_altro))
    check("verifica: hash da solo (NX-OS)", esito_verifica(md5_ok + "\n", md5_ok), (True, md5_ok))
    check("verifica: md5sum di linux",
          esito_verifica(f"{md5_ok}  /tmp/x.bin", md5_ok), (True, md5_ok))
    check("verifica: maiuscole",
          esito_verifica(f"Verified (flash:x) = {md5_ok.upper()}", md5_ok), (True, md5_ok))
    # L'eco del comando riporta l'hash che gli abbiamo mandato noi: se
    # l'apparato non ha risposto altro, l'esito e' "non lo so", non "verificato".
    eco = f"verify /md5 flash:x.bin {md5_ok}"
    check("verifica: solo l'eco del comando", esito_verifica(eco, md5_ok, "md5", eco), (None, None))
    # L'eco puo' arrivare col prompt davanti o spezzata a capo dal terminale,
    # e allora non comincia piu' col comando. Dove il comando contiene l'hash
    # (verify di IOS e ASA), senza "Verified"/"Computed" non c'e' conferma.
    check("verifica: eco col prompt, poi errore",
          esito_verifica(f"Switch#{eco}\n%Error verifying flash:x.bin", md5_ok, "md5", eco),
          (None, None))
    check("verifica: eco spezzata a capo",
          esito_verifica(f"verify /md5 flash:x.bin\n{md5_ok}\n", md5_ok, "md5", eco), (None, None))
    check("verifica: comando non supportato",
          esito_verifica("% Invalid input detected at '^' marker.", md5_ok), (None, None))
    sha_ok = "a" * 128
    check("verifica: sha512", esito_verifica(f"Verified (flash:x) = {sha_ok}", sha_ok, "sha512"),
          (True, sha_ok))
    # Chiesto sha512, l'apparato ha risposto con altro: non e' una conferma.
    check("verifica: hash della lunghezza sbagliata",
          esito_verifica(f"Verified (flash:x) = {md5_ok}", sha_ok, "sha512"), (None, None))

    # L'hash lo incolla l'operatore, e arriva da una pagina web o da una mail:
    # quello che si puo' ripulire va ripulito, quello che non e' un hash va
    # respinto PRIMA di partire. Scoprirlo dopo dieci minuti di upload
    # significa leggere "file corrotto" dove il file non c'entra niente.
    def problema_su(testo, algo="md5"):
        return normalizza_hash(testo, algo)[1] is not None

    check("hash: spazi e a capo tolti",
          normalizza_hash(f"  {md5_ok[:16]} {md5_ok[16:]}\n ", "md5"), (md5_ok, None))
    check("hash: maiuscole ammesse", normalizza_hash(md5_ok.upper(), "md5"), (md5_ok, None))
    check("hash: vuoto respinto", problema_su("   "), True)
    # Sul campo vuoto il messaggio deve dire le due strade che ci sono
    # (incollare l'hash o togliere la spunta), non lamentarsi della lunghezza:
    # chi ha lasciato il campo vuoto lo sa gia' che e' vuoto.
    check("hash: vuoto, il messaggio nomina la spunta",
          "spunta" in (normalizza_hash("   ", "md5")[1] or ""), True)
    check("hash: caratteri non esadecimali respinti", problema_su("zz" + md5_ok[2:]), True)
    check("hash: lunghezza sbagliata respinta", problema_su(md5_ok[:30]), True)
    check("hash: sha512 buono", normalizza_hash(sha_ok, "sha512"), (sha_ok, None))
    # Incollare un sha512 con la tendina su md5 e' l'errore piu' probabile:
    # il messaggio deve dire quale delle due cose e' da cambiare.
    check("hash: sha512 con la tendina su md5",
          "sha512" in (normalizza_hash(sha_ok, "md5")[1] or ""), True)

    # testi informativi mostrati dalla GUI
    check("resource_path conserva il nome", os.path.basename(resource_path(GUIDA_NAME)), GUIDA_NAME)
    # Una guida per lingua: GUIDA.txt e GUIDE.txt, con le stesse regole.
    for lingua in ("it", "en"):
        nome_guida = tr(GUIDA_NAME, lingua)
        guida = guida_text(lingua)
        if not guida.strip():
            failures.append(f"{nome_guida} non leggibile ({resource_path(nome_guida)}): "
                            "il pulsante Info non avrebbe niente da mostrare")
        elif f"v{__version__} " not in guida:
            failures.append(f"{nome_guida} non riporta la versione v{__version__}")
        else:
            # La guida la legge chi ha in mano solo l'eseguibile: parlargli di
            # sorgenti, test o compilazione sarebbe rimandarlo a roba che non ha.
            # Quella parte sta in LEGGIMI.txt, che nell'exe non entra.
            basso = guida.lower()
            for parola in ("crea-build", "pyinstaller", "esegui-test", ".py", "pip install"):
                if parola in basso:
                    failures.append(f"{nome_guida} cita {parola!r}: e' roba da sviluppo, "
                                    "va in LEGGIMI.txt")

    # Il numero di versione e' scritto a mano in piu' punti e dimenticarne uno
    # non rompe niente: si scopre a programma aperto, con la finestra che dice
    # una versione e la guida un'altra. Qui si controllano tutti.
    #
    # Questi file non entrano nell'eseguibile, quindi si guardano solo se ci
    # sono, cioe' quando il selftest gira dai sorgenti (come fa Crea-build.bat).
    # version.txt lo confrontano gia' i .bat di compilazione, prima di partire.
    cartella_progetto = os.path.dirname(os.path.abspath(__file__))
    for nome_file in ("LEGGIMI.txt", "FileTrasf-inator.bat"):
        percorso = os.path.join(cartella_progetto, nome_file)
        if not os.path.exists(percorso):
            continue
        with open(percorso, encoding="utf-8", errors="replace") as fh:
            if f"v{__version__} " not in fh.read():
                failures.append(f"{nome_file} non riporta la versione v{__version__}")

    # I .bat vanno CRLF: con il solo LF cmd a volte non trova un'etichetta
    # (vedi LEGGIMI.txt, STRUTTURA DELLA CARTELLA), e un editor che li
    # risalva con LF non lo fa vedere.
    for nome_file in sorted(os.listdir(cartella_progetto)):
        if not nome_file.lower().endswith(".bat"):
            continue
        with open(os.path.join(cartella_progetto, nome_file), "rb") as fh:
            contenuto = fh.read()
        if contenuto.count(b"\n") != contenuto.count(b"\r\n"):
            failures.append(f"{nome_file} ha fine riga LF: va salvato CRLF")

    # Icona: la controlla anche PyInstaller, ma qui l'errore arriva prima.
    icona = resource_path(ICONA_NAME)
    try:
        with open(icona, "rb") as fh:
            firma = fh.read(4)
    except OSError:
        failures.append(f"icona non trovata ({icona})")
    else:
        if firma != b"\x00\x00\x01\x00":
            failures.append(f"{os.path.basename(icona)} non e' un .ico valido (firma {firma!r})")

    # Barra delle applicazioni: senza finestra deve spegnersi in silenzio.
    # E' la proprieta' che conta piu' di tutte, perche' l'avanzamento
    # sull'icona non vale un trasferimento interrotto.
    barra = BarraApplicazioni(None)
    try:
        barra.avanzamento(50.0)
        barra.errore()
        barra.avviso()
        barra.spegni()
        barra.chiudi()
    except Exception as e:
        failures.append(f"BarraApplicazioni senza finestra solleva {type(e).__name__}: {e}")

    for etichetta, testo, atteso in (
            ("nota su Importa da file", TOOLTIP_IMPORTA_HOST, "#"),
            ("nota sull'hash", TOOLTIP_HASH, "verify /"),
            ("info device type", DEVICE_TYPE_INFO, NETMIKO_PLATFORMS_URL)):
        for lingua in ("it", "en"):
            if atteso not in tr(testo, lingua):
                failures.append(f"{etichetta} ({lingua}): manca {atteso!r}")

    if failures:
        print(f"SELFTEST FALLITO ({len(failures)} problemi):")
        for f in failures:
            print("  -", f)
        return 1
    print("SELFTEST OK — tutti i controlli superati.")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    LINGUA = lingua_da_usare(carica_lingua())
    App().run()
