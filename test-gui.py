"""Smoke test della GUI: costruisce l'App, esercita i percorsi che non
richiedono rete, poi chiude. Nessun dispositivo coinvolto.

    python test-gui.py
"""
import importlib.util
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback

sys.dont_write_bytecode = True          # niente __pycache__ nella cartella

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "FileTrasf-inator.py")
sys.path.insert(0, HERE)

spec = importlib.util.spec_from_file_location("ft", TARGET)
ft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ft)

errors = []


def check(label, fn):
    try:
        fn()
        print(f"  ok   {label}")
    except Exception as e:
        errors.append(f"{label}: {type(e).__name__}: {e}")
        print(f"  FAIL {label}: {type(e).__name__}: {e}")
        traceback.print_exc()


print("Costruzione App...")
app = ft.App()
app.root.withdraw()  # niente finestra a video
print("  ok   App costruita")

check("toggle upload", lambda: (app.operation.set("upload"), app._toggle_operation()))
check("toggle download", lambda: (app.operation.set("download"), app._toggle_operation()))
check("toggle batch upload", lambda: (app.batch_operation.set("upload"), app._toggle_batch_operation()))
check("toggle batch download", lambda: (app.batch_operation.set("download"), app._toggle_batch_operation()))

check("abilita sezione trasferimento", lambda: app._set_transfer_enabled(True))
check("disabilita sezione trasferimento", lambda: app._set_transfer_enabled(False))

# ogni device type deve produrre opzioni fs e hint validi
def all_device_types():
    for dt in ft.DEVICE_TYPES:
        app.device_type.set(dt)
        app._apply_device_type_options()
        assert app.cmds()["label"], dt
check("tutti i device type", all_device_types)

app.device_type.set("cisco_ios")

check("riempimento treeview file", lambda: app._fill_file_tree(
    [{"name": "img.bin", "size": 12345, "date": "Aug 11 2025"}], 999999))
check("svuotamento treeview", lambda: app._file_tree_clear())
check("riga batch nuova", lambda: app._batch_row("10.0.0.1", "in corso", "", "run"))
check("riga batch aggiornata", lambda: app._batch_row("10.0.0.1", "OK", "completato", "ok"))

check("log", lambda: app.log("riga di prova", "10.0.0.1"))
check("pulisci log", lambda: app._clear_log())
check("stato test", lambda: app._set_test_status("prova", "green"))
check("progresso", lambda: app._set_progress(42.0, "prova"))


def avanzamento_icona():
    """Avanzamento sul pulsante nella barra delle applicazioni.

    La finestra qui e' nascosta, quindi non c'e' niente da vedere: si
    controlla che il percorso COM venga percorso per intero senza sollevare
    nulla, valori fuori scala compresi, e che i tre stati di _set_progress
    siano accettati. Il colpo d'occhio sull'icona vera si fa con l'exe.
    """
    app.barra.avanzamento(0.0)
    app.barra.avanzamento(55.5)
    app.barra.avanzamento(1e9)          # fuori scala: va limitato, non deve esplodere
    app.barra.avanzamento(-40.0)
    app.barra.errore()
    app.barra.avviso()
    app.barra.spegni()
    for stato in ("corso", "errore", "avviso", "fermo"):
        app._set_progress(70.0, f"prova {stato}", stato)
    app._set_batch_progress(30.0)
    app._fine_coda(3, 3)
    app._fine_coda(2, 3)
    app._fine_coda(2, 3, 1)
    app.barra.spegni()
check("avanzamento sull'icona", avanzamento_icona)

def buff_default():
    assert app.buff_bytes() == 128 * 1024, app.buff_bytes()
check("buffer default", buff_default)

def buff_bounds():
    app.buff_size_kb.set("999999"); assert app.buff_bytes() == 8192 * 1024, app.buff_bytes()
    app.buff_size_kb.set("1");      assert app.buff_bytes() == 8 * 1024
    app.buff_size_kb.set("pippo");  assert app.buff_bytes() == 128 * 1024
    app.buff_size_kb.set("128")
check("limiti buffer", buff_bounds)

def timeout_bounds():
    app.timeout_s.set("99999"); assert app.timeout_val() == 300
    app.timeout_s.set("0");     assert app.timeout_val() == 5
    app.timeout_s.set("x");     assert app.timeout_val() == 30
    app.timeout_s.set("30")
check("limiti timeout", timeout_bounds)

def fs_norm():
    for raw, want in (("flash:", "flash:/"), ("flash:/", "flash:/"),
                      (" /tmp/ ", "/tmp/"), ("bootflash:", "bootflash:/")):
        app.remote_fs.set(raw)
        got = ft.Ctx(app).fs
        assert got == want, f"{raw!r} -> {got!r}, atteso {want!r}"
    app.remote_fs.set("flash:")
check("normalizzazione filesystem", fs_norm)

def batch_hosts():
    app.batch_hosts.insert("1.0", "10.0.0.1\n # commento\n10.0.0.2\n10.0.0.1\n\n  10.0.0.3  \n")
    got = app._batch_host_list()
    assert got == ["10.0.0.1", "10.0.0.2", "10.0.0.3"], got
check("parsing elenco host (dedup + commenti)", batch_hosts)

def cleanup_cmds():
    app.host.set("10.0.0.9")
    app.restore_after.set(True)
    app._session_ctx = ft.Ctx(app)
    app._scp_applied = ["ip scp server enable"]
    app._aaa_applied = [ft.AAA_AUTHZ_CMD]
    got = app._cleanup_commands()
    assert got == ["no ip scp server enable", f"no {ft.AAA_AUTHZ_CMD}"], got
    # la checkbox va riletta alla disconnessione, non alla connessione
    app.restore_after.set(False)
    app._sync_restore_flag()
    # Tolta la spunta non si tocca NIENTE, AAA compresa: l'utente ha detto di
    # lasciare stare la configurazione e non tocca al programma decidere quale
    # delle righe che ha scritto conta meno delle altre.
    assert app._cleanup_commands() == [], app._cleanup_commands()
    app._scp_applied, app._aaa_applied = [], []
    assert app._cleanup_commands() == []
    app.restore_after.set(True)
check("comandi di ripristino", cleanup_cmds)


def ripristino_uguale_nelle_due_modalita():
    """Singolo dispositivo e coda devono ripristinare le stesse cose.

    Erano due calcoli scritti a parte e avevano gia' divergiuto sulla AAA:
    stessa etichetta sulla spunta, due comportamenti diversi. Ora il calcolo e'
    uno solo, e questo controllo serve a impedire che tornino a essere due.
    """
    app.host.set("10.0.0.9")
    applicati = ["ip scp server enable", ft.AAA_AUTHZ_CMD]
    for spunta in (True, False):
        app.restore_after.set(spunta)
        ctx = ft.Ctx(app)
        app._session_ctx = ctx
        app._scp_applied = ["ip scp server enable"]
        app._aaa_applied = [ft.AAA_AUTHZ_CMD]
        singolo = app._cleanup_commands()
        coda = ft.comandi_ripristino(ctx, applicati)
        assert singolo == coda, f"spunta={spunta}: singolo={singolo}, coda={coda}"
        atteso = ["no ip scp server enable", f"no {ft.AAA_AUTHZ_CMD}"] if spunta else []
        assert singolo == atteso, f"spunta={spunta}: {singolo}"
    app._scp_applied, app._aaa_applied = [], []
    app._session_ctx = None
    app.restore_after.set(True)
check("ripristino uguale nelle due modalita'", ripristino_uguale_nelle_due_modalita)

def ctx_snapshot():
    app.host.set("10.0.0.1")
    app.username.set("admin")
    app.password.set("pw")
    app.enable_pw.set("")
    app.device_type.set("cisco_ios")
    app.remote_fs.set("flash:")
    ctx = ft.Ctx(app)
    assert ctx.host == "10.0.0.1", ctx.host
    assert ctx.secret == "pw", ctx.secret          # fallback su password
    assert ctx.fs == "flash:/", ctx.fs
    assert ctx.cmds["label"].startswith("Cisco")
    p = ctx.netmiko_params()
    assert p["host"] == "10.0.0.1" and p["device_type"] == "cisco_ios", p
    assert p["timeout"] == ctx.timeout and p["fast_cli"] is False
    # netmiko 4 apre la TCP con conn_timeout: senza, il campo Timeout non
    # varrebbe per la sessione CLI (resterebbe fisso a 10 s)
    assert p["conn_timeout"] == ctx.timeout, p
    # il clone non deve toccare l'originale
    c2 = ctx.with_host(" 10.0.0.2 ")
    assert c2.host == "10.0.0.2" and ctx.host == "10.0.0.1"
    assert c2.username == "admin"
    # enable password esplicita
    app.enable_pw.set("secreto")
    assert ft.Ctx(app).secret == "secreto"
    app.enable_pw.set("")
    # lo snapshot congela: cambiare la GUI dopo non deve cambiare il ctx
    app.host.set("10.9.9.9")
    assert ctx.host == "10.0.0.1"
check("snapshot Ctx", ctx_snapshot)

def decide_routing():
    """In coda le domande vanno risolte dalle checkbox, non da un dialogo."""
    ctx = ft.Ctx(app, host="10.0.0.1")
    ctx.auto_scp, ctx.auto_aaa = True, False
    decide = lambda title, _m: (ctx.auto_scp if "SCP" in title else ctx.auto_aaa)
    assert decide("SCP Server", "") is True
    assert decide("AAA Authorization", "") is False
    ctx.auto_scp, ctx.auto_aaa = False, True
    assert decide("SCP Server", "") is False
    assert decide("AAA Authorization", "") is True
check("instradamento risposte in coda", decide_routing)

def configure_dict_form():
    """Il bridge passa le opzioni come dict: verificarne la forma."""
    app.batch_start_btn.configure({"state": "disabled"})
    assert str(app.batch_start_btn.cget("state")) == "disabled"
    app.batch_start_btn.configure({"state": "normal"})
    assert str(app.batch_start_btn.cget("state")) == "normal"
check("configure con dict (usata dal bridge)", configure_dict_form)

def finestre_info():
    """Buffer, device type e guida devono aprirsi e chiudersi."""
    for nome, apri in (("buffer", app._show_buffer_info),
                       ("device type", app._show_device_info),
                       ("guida", app._show_guida)):
        win = apri()
        assert win is not None, f"finestra {nome} non aperta"
        app.root.update_idletasks()
        win.destroy()
    app.root.update_idletasks()

# Senza la guida leggibile _show_guida aprirebbe un messagebox, che bloccherebbe
# il test: lo si verifica prima, e se manca ci si ferma qui. Segnarlo e andare
# avanti non basta: il test resterebbe appeso al dialogo invece di fallire.
def guida_reperibile():
    assert ft.guida_text().strip(), "GUIDA.txt non leggibile"
check("GUIDA reperibile", guida_reperibile)
if not ft.guida_text().strip():
    print(f"\nSMOKE TEST FALLITO: GUIDA.txt non leggibile ({ft.resource_path(ft.GUIDA_NAME)})")
    sys.exit(1)
check("finestre informative", finestre_info)

def icona():
    """L'icona deve esistere ed essere accettata da Tk.

    _imposta_icona ingoia apposta l'errore (un'icona mancante non deve
    impedire l'avvio del programma): qui la si rimette senza rete, cosi' un
    file assente o non valido fa fallire il test invece di passare
    inosservato lasciando le finestre con l'icona di Tk.
    """
    percorso = ft.resource_path(ft.ICONA_NAME)
    assert os.path.exists(percorso), f"icona mancante: {percorso}"
    app.root.iconbitmap(default=percorso)
check("icone accettate da Tk", icona)

def tooltip():
    tip = app.import_tip
    assert "#" in tip.testo, "la nota non spiega i commenti"
    tip.mostra()
    app.root.update_idletasks()
    assert tip._win is not None, "la nota non e' comparsa"
    tip.nascondi()
    app.root.update_idletasks()
    assert tip._win is None, "la nota non e' sparita"
    tip._programma()        # comparsa ritardata...
    tip.nascondi()          # ...annullata prima che scatti
    assert tip._dopo is None
check("nota a comparsa su Importa da file", tooltip)

MD5_FINTO = "d41d8cd98f00b204e9800998ecf8427e"


def legati_a(variabile, tipo):
    """I widget della finestra legati a una certa variabile."""
    trovati = []

    def scava(widget):
        for figlio in widget.winfo_children():
            if isinstance(figlio, tipo) and str(figlio.cget("textvariable")) == str(variabile):
                trovati.append(figlio)
            scava(figlio)

    scava(app.root)
    return trovati


def verifica_checksum_gui():
    """Tendine e campi dell'hash: due per parte, una scelta sola.

    Ogni scheda ha i suoi widget, ma la variabile e' la stessa: il file da
    caricare e' uno e l'hash che il vendor gli ha messo accanto pure, che lo
    si mandi a un apparato o a venti.

    Le tendine devono restare "readonly" anche dopo il giro che abilita la
    sezione trasferimento, che rimette i widget su "normal": su una combobox
    vorrebbe dire poterci scrivere a mano un algoritmo che non esiste, e
    scoprirlo con l'apparato gia' in linea.
    """
    tendine = legati_a(app.verify_algo, ft.ttk.Combobox)
    campi = legati_a(app.verify_hash, ft.ttk.Entry)
    assert len(tendine) == 2, f"tendine trovate: {len(tendine)}"
    assert len(campi) == 2, f"campi hash trovati: {len(campi)}"
    for t in tendine:
        assert list(t.cget("values")) == list(ft.ALGORITMI_HASH), t.cget("values")

    app.verify_algo.set("sha512")
    app.verify_hash.set(MD5_FINTO)
    app.root.update_idletasks()
    for t in tendine:
        assert t.get() == "sha512", f"tendina ferma su {t.get()}"
    for c in campi:
        assert c.get() == MD5_FINTO, f"campo hash fermo su {c.get()!r}"

    app._set_transfer_enabled(True)
    for t in tendine:
        assert str(t.cget("state")) == "readonly", f"tendina passata a {t.cget('state')}"
    app._set_transfer_enabled(False)

    # Quello che leggono i thread e' il Ctx, non i widget.
    app.verify_checksum.set(True)
    app.verify_algo.set("md5")
    ctx = ft.Ctx(app)
    assert ctx.verify is True and ctx.verify_algo == "md5", (ctx.verify, ctx.verify_algo)
    assert ctx.verify_hash == MD5_FINTO, ctx.verify_hash
    app.verify_checksum.set(False)
    app.verify_hash.set("")
    app.verify_algo.set(ft.ALGO_DEFAULT)
    assert ft.Ctx(app).verify is False
check("verifica checksum: tendine e campi hash", verifica_checksum_gui)


def hash_obbligatorio_con_la_spunta():
    """Con la verifica attiva l'hash serve, e deve essere un hash davvero.

    Il controllo sta prima della partenza apposta: un hash sbagliato scoperto
    a upload finito verrebbe letto come "file corrotto" e si rifarebbe tutto
    per niente. Qui il messagebox viene sostituito, altrimenti il test si
    fermerebbe su un dialogo ad aspettare un clic che non arriva.
    """
    avvisi = []
    vero_warning = ft.messagebox.showwarning
    ft.messagebox.showwarning = lambda titolo, testo, **k: avvisi.append(testo)
    try:
        app.verify_checksum.set(False)
        app.verify_hash.set("")
        assert app._validate_verify_fields("upload") is True, "senza spunta non deve chiedere nulla"
        assert not avvisi, avvisi

        app.verify_checksum.set(True)
        assert app._validate_verify_fields("upload") is False, "hash vuoto accettato"
        assert avvisi, "hash vuoto rifiutato senza dire perche'"

        app.verify_hash.set("questo-non-e-un-hash")
        assert app._validate_verify_fields("upload") is False, "hash non esadecimale accettato"

        app.verify_algo.set("md5")
        app.verify_hash.set("a" * 128)
        assert app._validate_verify_fields("upload") is False, "sha512 accettato con la tendina su md5"
        assert "sha512" in avvisi[-1], f"l'avviso non suggerisce la tendina: {avvisi[-1]}"

        # come viene da una pagina web: maiuscole, spazi in mezzo e ai bordi
        app.verify_hash.set(f"  {MD5_FINTO[:16].upper()} {MD5_FINTO[16:].upper()}  ")
        assert app._validate_verify_fields("upload") is True, avvisi[-1:]
        # e nel Ctx ci finisce ripulito, perche' e' quello che va sull'apparato
        assert ft.Ctx(app).verify_hash == MD5_FINTO, ft.Ctx(app).verify_hash
    finally:
        ft.messagebox.showwarning = vero_warning
        app.verify_checksum.set(False)
        app.verify_hash.set("")
        app.verify_algo.set(ft.ALGO_DEFAULT)
check("hash obbligatorio quando la verifica e' attiva", hash_obbligatorio_con_la_spunta)


def verifica_rifiutata_dove_non_si_puo():
    """Spunta messa su una piattaforma senza comando di verifica: si ferma prima.

    Lasciar partire e scrivere "non disponibile" nel log a fine corsa vuol dire
    che chi guarda la riga di stato vede "Completato" e crede al controllo.
    """
    avvisi = []
    vero_warning = ft.messagebox.showwarning
    ft.messagebox.showwarning = lambda titolo, testo, **k: avvisi.append(testo)
    try:
        app.verify_checksum.set(True)
        app.verify_algo.set("md5")
        app.verify_hash.set(MD5_FINTO)
        app.device_type.set("juniper_junos")
        assert app._validate_verify_fields("upload") is False, "verifica accettata dove non esiste"
        assert "Junos" in avvisi[-1], avvisi[-1]
        # In download l'hash lo calcola il programma sulla copia scaricata:
        # il comando dell'apparato non serve, e la spunta va bene ovunque.
        assert app._validate_verify_fields("download") is True, avvisi[-1:]
        app.device_type.set("generic")
        assert app._validate_verify_fields("upload") is False
        assert app._validate_verify_fields("download") is True, avvisi[-1:]
        app.device_type.set("cisco_ios")
        assert app._validate_verify_fields("upload") is True, avvisi[-1:]
    finally:
        ft.messagebox.showwarning = vero_warning
        app.device_type.set("cisco_ios")
        app.verify_checksum.set(False)
        app.verify_hash.set("")
check("verifica rifiutata sulle piattaforme senza comando", verifica_rifiutata_dove_non_si_puo)


def parametri_riletti_all_avvio():
    """Buffer, timeout e verifica si leggono all'Avvia, non al test connessione.

    Il Ctx della sessione viene scattato al test. La spunta della verifica di
    solito si mette DOPO, e fino alla 5.2.4 finiva in un Ctx che non la
    conteneva: il trasferimento chiudeva su "Completato" senza che nessuno
    avesse controllato niente. Stessa cosa per un buffer cambiato fra un
    trasferimento e l'altro, che restava quello del test.
    """
    app.host.set("10.0.0.1")
    app.username.set("admin")
    app.password.set("pw")
    app.verify_checksum.set(False)
    app.verify_hash.set("")
    app.buff_size_kb.set("128")
    app.timeout_s.set("30")
    app._session_ctx = ft.Ctx(app)          # come al test connessione
    try:
        app.verify_checksum.set(True)
        app.verify_hash.set(MD5_FINTO)
        app.buff_size_kb.set("64")
        app.timeout_s.set("45")
        app.operation.set("upload")
        app.upload_file.set("immagine.bin")
        ctx = app._ctx_trasferimento()
        assert ctx.verify is True, "spunta messa dopo il test ignorata"
        assert ctx.verify_hash == MD5_FINTO, ctx.verify_hash
        assert ctx.buff == 64 * 1024, ctx.buff
        assert ctx.timeout == 45, ctx.timeout
        assert ctx.upload_file == "immagine.bin"
        # host e credenziali restano quelli della sessione aperta
        assert ctx.host == "10.0.0.1" and ctx.username == "admin"
        # e il Ctx della sessione non viene toccato: e' una copia
        assert app._session_ctx.verify is False and app._session_ctx.buff == 128 * 1024
    finally:
        app._session_ctx = None
        app.verify_checksum.set(False)
        app.verify_hash.set("")
        app.buff_size_kb.set("128")
        app.timeout_s.set("30")
        app.upload_file.set("")
check("parametri del trasferimento riletti all'Avvia", parametri_riletti_all_avvio)


def chiusura_durante_operazione():
    """Chiudere la finestra con un'operazione in corso: prima si aspetta che finisca.

    Distruggere subito la finestra ucciderebbe il thread col processo, e in
    coda e' nel finally di ogni apparato che la configurazione viene rimessa
    a posto. Qui l'operazione e' un thread finto e _destroy viene sostituito
    da un contatore: si controlla l'ordine, non la chiusura vera.
    """
    distrutto = []
    vero_yesno = ft.messagebox.askyesno
    ft.messagebox.askyesno = lambda *a, **k: True
    app._destroy = lambda: distrutto.append(True)
    via = threading.Event()

    def operazione():
        via.wait(5)
        app._busy = False

    thread = threading.Thread(target=operazione, daemon=True)
    try:
        app._busy = True
        app._op_thread = thread
        thread.start()
        app._on_close()
        assert app._closing, "la chiusura deve passare dal thread di attesa"
        for _ in range(5):
            app.root.update()
            time.sleep(0.02)
        assert not distrutto, "finestra distrutta con l'operazione ancora in corso"
        via.set()
        thread.join(5)
        for _ in range(100):
            app.root.update()
            if distrutto:
                break
            time.sleep(0.02)
        assert distrutto, "a operazione finita la finestra non e' stata chiusa"
    finally:
        via.set()
        ft.messagebox.askyesno = vero_yesno
        del app._destroy
        app._closing = False
        app._busy = False
        app._annulla = False
        app._op_thread = None
check("chiusura con operazione in corso: si aspetta", chiusura_durante_operazione)


# --- trasferimento singolo con controfigure --------------------------------
# Al posto del worker SCP e della sessione CLI: niente rete, e si vede cosa il
# programma ha chiesto di fare.
class WorkerSpia:
    creati = []

    def __init__(self, *a, **k):
        self.connesso = False
        self.senza_conferma = False
        self.file_accettato = False
        WorkerSpia.creati.append(self)

    def connect(self):
        self.connesso = True

    def upload(self, src, remote):
        self.file_accettato = True      # cade a meta' dati: a bordo resta un pezzo
        raise OSError("Connection reset by peer")

    def download(self, remote, local):
        raise OSError("Connection reset by peer")

    def disconnect(self):
        pass

    def cancel(self):
        pass


class SessioneSpia:
    ultima = None
    cancellati = []

    def __init__(self, *a, **k):
        self.chiusa = False
        SessioneSpia.ultima = self

    def connect(self):
        pass

    def listing(self, fs=None):
        return "", [], None

    def verifica(self, path, atteso, algo):
        return None, "esito della verifica non riconosciuto"

    def delete(self, path):
        SessioneSpia.cancellati.append(path)
        return True

    def close(self):
        self.chiusa = True


def svuota_bridge():
    app.bridge._pump()
    app.root.update_idletasks()


def file_temporaneo(contenuto=b""):
    fd, percorso = tempfile.mkstemp(prefix="ft_gui_")
    with os.fdopen(fd, "wb") as fh:
        fh.write(contenuto)
    return percorso


def con_controfigure(prova):
    """Esegue `prova` con TransferWorker e DeviceSession sostituiti e il log
    catturato; restituisce le righe di log."""
    righe = []
    veri = (ft.TransferWorker, ft.DeviceSession)
    ft.TransferWorker, ft.DeviceSession = WorkerSpia, SessioneSpia
    WorkerSpia.creati = []
    app.log = lambda messaggio, host="": righe.append(messaggio)
    try:
        prova()
    finally:
        ft.TransferWorker, ft.DeviceSession = veri
        del app.log
        app._annulla = False
        app._busy = False
        app.session = None
        app._session_ctx = None
        app._connection_tested = False
        app.device_type.set("cisco_ios")
    return righe


def annulla_prima_del_canale_scp():
    """Annulla premuto mentre si legge lo spazio o si chiude la CLI: il worker
    non c'e' ancora. Fino alla 5.2.5 la richiesta andava persa e il
    trasferimento partiva lo stesso."""
    sorgente = file_temporaneo(b"x" * 100)

    def prova():
        app.worker = None
        app._cancel()
        ctx = ft.Ctx(app)
        ctx.operation, ctx.upload_file = "upload", sorgente
        app._busy = True
        app._run_transfer(ctx)
        assert not any(w.connesso for w in WorkerSpia.creati), "canale SCP aperto dopo Annulla"
        svuota_bridge()
        assert "Annullato" in app.status_var.get(), app.status_var.get()
    try:
        con_controfigure(prova)
    finally:
        os.remove(sorgente)
check("Annulla prima del canale SCP: non parte niente", annulla_prima_del_canale_scp)


def file_incompleto_sempre_segnalato():
    """Upload fallito dove il programma non puo' cancellare (nessuna CLI, o
    piattaforma senza comando di cancellazione): il log dice cosa resta a bordo."""
    sorgente = file_temporaneo(b"x" * 100)

    def senza_cli():
        app.device_type.set("generic")
        ctx = ft.Ctx(app)
        ctx.operation, ctx.upload_file = "upload", sorgente
        app._busy = True
        app._run_transfer(ctx)

    def senza_delete():
        app.device_type.set("huawei")
        app._restore_session(ft.Ctx(app), "flash:/img.bin")

    try:
        for prova in (senza_cli, senza_delete):
            righe = con_controfigure(prova)
            assert any("file incompleto" in r for r in righe), (prova.__name__, righe)
    finally:
        os.remove(sorgente)
check("file incompleto a bordo sempre segnalato", file_incompleto_sempre_segnalato)


def upload_rifiutato_non_propone_di_cancellare():
    """Upload rifiutato prima che l'apparato accetti il file ("Privilege
    denied" con la AAA che manca): un file con quel nome che c'era gia' e'
    intatto. Fino alla 5.3.1 il programma proponeva di cancellarlo come file
    incompleto, e un si' cancellava l'immagine buona con delete /force."""
    sorgente = file_temporaneo(b"x" * 100)
    domande = []

    class WorkerRespinto(WorkerSpia):
        def upload(self, src, remote):
            raise OSError("Privilege denied")       # file_accettato resta False

    def prova():
        ft.TransferWorker = WorkerRespinto
        SessioneSpia.cancellati = []
        app._ask_yn = lambda titolo, testo: domande.append(titolo) or True
        app.session = SessioneSpia()               # CLI aperta: dopo si riapre
        ctx = ft.Ctx(app)
        ctx.operation, ctx.upload_file = "upload", sorgente
        app._busy = True
        app._run_transfer(ctx)

    try:
        righe = con_controfigure(prova)
        assert "File parziale" not in domande, domande
        assert not SessioneSpia.cancellati, f"cancellato a bordo: {SessioneSpia.cancellati}"
        assert not any("file incompleto" in r for r in righe), righe
        assert any("Privilege denied" in r for r in righe), righe
    finally:
        del app._ask_yn
        os.remove(sorgente)
check("upload rifiutato prima del file: niente da cancellare a bordo",
      upload_rifiutato_non_propone_di_cancellare)


def sessione_chiusa_se_il_listing_fallisce():
    """CLI riaperta ma listing fallito: "Disconnetti" si spegne, quindi la
    sessione va chiusa qui o terrebbe occupata la vty."""
    class SessioneKo(SessioneSpia):
        def listing(self, fs=None):
            raise OSError("timed out")

    def prova():
        ft.DeviceSession = SessioneKo
        app._restore_session(ft.Ctx(app), None)
        assert app.session is None, "sessione rimasta aperta con Disconnetti spento"
        assert SessioneSpia.ultima.chiusa, "la SSH non e' stata chiusa"
    con_controfigure(prova)
check("listing fallito dopo il trasferimento: sessione chiusa", sessione_chiusa_se_il_listing_fallisce)


def esito_checksum_sulla_riga_di_stato():
    """Verifica non riconosciuta: la riga di stato non puo' dire solo
    "Completato". In download l'hash lo calcola il programma sulla copia."""
    copia = file_temporaneo(b"")                  # md5 del file vuoto = MD5_FINTO

    def prova():
        ctx = ft.Ctx(app)
        ctx.verify, ctx.verify_algo, ctx.verify_hash = True, "md5", MD5_FINTO
        ctx.operation = "upload"
        app.session = SessioneSpia()
        app._verifica_checksum(ctx, "flash:/img.bin")
        svuota_bridge()
        assert app.status_var.get().startswith("⚠"), app.status_var.get()

        ctx.operation = "download"
        app.session = None
        app._verifica_checksum(ctx, copia)
        svuota_bridge()
        assert app.status_var.get() == "Completato — checksum md5 OK", app.status_var.get()
        ctx.verify_hash = "0" * 32
        app._verifica_checksum(ctx, copia)
        svuota_bridge()
        assert "NON corrisponde" in app.status_var.get(), app.status_var.get()
    try:
        con_controfigure(prova)
    finally:
        os.remove(copia)
check("esito del checksum sulla riga di stato", esito_checksum_sulla_riga_di_stato)


def parametri_cambiati_durante_il_trasferimento():
    """Host cambiato a trasferimento in corso: la sessione non si tocca
    subito, ma a fine trasferimento il test va rifatto. Fino alla 5.2.5 il
    cambio andava perso e il prossimo Avvia andava al vecchio host."""
    try:
        app._connection_tested = True
        app._busy = True
        app.host.set("10.9.9.9")
        assert app._connection_tested, "sessione toccata a operazione in corso"
        app._busy = False
        app._finish_transfer_ui()
        assert app._connection_tested is False, "cambio di host perso"
        assert "test" in app.test_status_var.get().lower(), app.test_status_var.get()
    finally:
        app._connection_tested = False
        app._busy = False
check("parametri cambiati durante il trasferimento: test da rifare",
      parametri_cambiati_durante_il_trasferimento)


def coda_chiede_prima_di_sovrascrivere():
    """In coda nessuno puo' rispondere a meta' giro: la domanda sui file gia'
    scaricati si fa prima di partire, una volta sola."""
    cartella = tempfile.mkdtemp()
    open(os.path.join(cartella, "10.0.0.1_img.bin"), "wb").close()
    domande = []
    vero = ft.messagebox.askyesno
    try:
        app.batch_hosts.delete("1.0", "end")
        app.batch_hosts.insert("1.0", "10.0.0.1\n10.0.0.2\n")
        app.username.set("admin")
        app.password.set("pw")
        app.remote_fs.set("flash:")
        app.verify_checksum.set(False)
        app.batch_operation.set("download")
        app.batch_remote_name.set("img.bin")
        app.batch_dir.set(cartella)

        ft.messagebox.askyesno = lambda titolo, testo, **k: domande.append(testo) or False
        assert app._validate_batch() is False, "file sovrascritti senza chiedere"
        assert domande and "10.0.0.1_img.bin" in domande[0], domande
        ft.messagebox.askyesno = lambda *a, **k: True
        assert app._validate_batch() is True

        os.remove(os.path.join(cartella, "10.0.0.1_img.bin"))
        domande.clear()
        ft.messagebox.askyesno = lambda titolo, testo, **k: domande.append(testo) or False
        assert app._validate_batch() is True and not domande, domande
    finally:
        ft.messagebox.askyesno = vero
        shutil.rmtree(cartella, ignore_errors=True)
        app.batch_hosts.delete("1.0", "end")
        app.batch_operation.set("upload")
        app.batch_remote_name.set("")
        app.batch_dir.set("")
check("coda: domanda sui file gia' presenti prima di partire", coda_chiede_prima_di_sovrascrivere)


def profilo_non_sovrascritto_senza_chiedere():
    """"Salva" su un profilo che esiste gia' prima chiede. Fino alla 5.3.1,
    caricato un profilo, ogni Salva lo riscriveva in silenzio con i campi
    correnti, host compreso. Il file dei profili e' uno temporaneo: quello
    vero, nella cartella dell'utente, non si tocca."""
    cartella = tempfile.mkdtemp()
    veri = (ft.APP_DIR, ft.PROFILES_FILE, ft.messagebox.askyesno)
    domande = []
    try:
        ft.APP_DIR = cartella
        ft.PROFILES_FILE = os.path.join(cartella, "profili.json")
        ft.messagebox.askyesno = lambda titolo, testo, **k: domande.append(testo) or False
        app.profile_name.set("")
        app.host.set("10.0.0.1")
        app._save_profile()                       # profilo nuovo: niente da chiedere
        assert not domande, domande
        assert ft.load_profiles()["10.0.0.1"]["host"] == "10.0.0.1"

        app.host.set("10.0.0.2")                  # profilo 10.0.0.1 selezionato
        app._save_profile()
        assert domande and "10.0.0.1" in domande[0], domande
        assert ft.load_profiles()["10.0.0.1"]["host"] == "10.0.0.1", "sovrascritto senza consenso"

        ft.messagebox.askyesno = lambda *a, **k: True
        app._save_profile()
        assert ft.load_profiles()["10.0.0.1"]["host"] == "10.0.0.2", "conferma data, ma non salvato"
    finally:
        ft.APP_DIR, ft.PROFILES_FILE, ft.messagebox.askyesno = veri
        shutil.rmtree(cartella, ignore_errors=True)
        app.profile_name.set("")
        app.host.set("")
        app._refresh_profile_list()
check("profilo esistente: Salva chiede prima di sovrascrivere", profilo_non_sovrascritto_senza_chiedere)


def test_generico_fallito_chiude_la_ssh():
    """Modalita' generica, test fallito (password sbagliata): la SSH di prova
    va chiusa. paramiko non lo fa da solo, e su un apparato a sessione singola
    il test successivo troverebbe la vty ancora occupata."""
    chiusi = []

    class ClientSpia:
        def set_missing_host_key_policy(self, politica):
            pass

        def connect(self, **k):
            raise ft.paramiko.AuthenticationException("Authentication failed.")

        def close(self):
            chiusi.append(True)

    vero = ft.paramiko.SSHClient
    ft.paramiko.SSHClient = ClientSpia
    try:
        app.device_type.set("generic")
        app._test_connection_thread(ft.Ctx(app))
        svuota_bridge()
        assert chiusi, "SSH di prova lasciata aperta dopo il test fallito"
        assert "fallita" in app.test_status_var.get(), app.test_status_var.get()
    finally:
        ft.paramiko.SSHClient = vero
        app.device_type.set("cisco_ios")
        app._connection_tested = False
check("test generico fallito: SSH di prova chiusa", test_generico_fallito_chiude_la_ssh)


def filesystem_obbligatorio():
    avvisi = []
    vero = ft.messagebox.showwarning
    ft.messagebox.showwarning = lambda titolo, testo, **k: avvisi.append(testo)
    try:
        app.host.set("10.0.0.1")
        app.username.set("admin")
        app.password.set("pw")
        app.remote_fs.set("  ")
        assert app._validate_connection_fields() is False, "File system vuoto accettato"
        assert avvisi and "File system" in avvisi[-1], avvisi
        app.remote_fs.set("flash:")
        assert app._validate_connection_fields() is True, avvisi[-1:]
    finally:
        ft.messagebox.showwarning = vero
        app.remote_fs.set("flash:")
check("File system obbligatorio", filesystem_obbligatorio)


def scelta_lingua():
    """La tendina della lingua salva la scelta e avvisa, nella lingua scelta,
    che vale dal prossimo avvio: la finestra aperta resta com'e'. Il file e'
    uno temporaneo: quello vero, nella cartella dell'utente, non si tocca."""
    cartella = tempfile.mkdtemp()
    veri = (ft.APP_DIR, ft.IMPOSTAZIONI_FILE, ft.messagebox.showinfo, ft.LINGUA)
    avvisi = []
    try:
        ft.APP_DIR = cartella
        ft.IMPOSTAZIONI_FILE = os.path.join(cartella, "impostazioni.json")
        ft.messagebox.showinfo = lambda titolo, testo, **k: avvisi.append(testo)
        ft.LINGUA = "it"
        app.lingua_combo.set("English")
        app._cambia_lingua()
        assert ft.carica_lingua() == "en", ft.carica_lingua()
        assert avvisi and "next time" in avvisi[-1], avvisi
        assert ft.LINGUA == "it", "lingua cambiata a finestra aperta"
        assert app.test_btn.cget("text") == "🔌  Test connessione", app.test_btn.cget("text")
        avvisi.clear()
        app.lingua_combo.set("Italiano")          # ripensamento prima di riavviare
        app._cambia_lingua()
        assert ft.carica_lingua() == "it", ft.carica_lingua()
        assert not avvisi, f"la lingua in uso non chiede un riavvio: {avvisi}"
    finally:
        ft.APP_DIR, ft.IMPOSTAZIONI_FILE, ft.messagebox.showinfo, ft.LINGUA = veri
        shutil.rmtree(cartella, ignore_errors=True)
check("tendina della lingua: salva e vale dal prossimo avvio", scelta_lingua)


check("pump del bridge", lambda: app.bridge._pump())
app.root.update()
check("update Tk", lambda: app.root.update())

app.bridge.stop()
app.root.destroy()


def finestra_in_inglese():
    """Con la lingua inglese nessuna scritta della finestra resta italiana:
    ognuna deve essere una delle traduzioni. Si costruisce una seconda App
    solo dopo aver chiuso la prima: le variabili Tk senza padrone finiscono
    nella prima finestra aperta, e due insieme si pesterebbero i piedi."""
    vera = ft.LINGUA
    ft.LINGUA = "en"
    en = None
    try:
        en = ft.App()
        en.root.withdraw()
        inglesi = set(ft.INGLESE.values())
        # Le scritte composte ("Cisco IOS: ...") sono un modello riempito:
        # valgono se combaciano con uno dei modelli inglesi.
        modelli = [re.compile(re.sub(r"\\{.*?\\}", ".+", re.escape(v)), re.S)
                   for v in inglesi if "{" in v]
        scritte = []

        def visita(w):
            try:
                if not str(w.cget("textvariable")):
                    scritte.append(str(w.cget("text")))
            except ft.tk.TclError:
                pass                        # widget senza testo: Frame, Text, ...
            if isinstance(w, ft.ttk.Notebook):
                scritte.extend(w.tab(s, "text") for s in w.tabs())
            if isinstance(w, ft.ttk.Treeview):
                scritte.extend(w.heading(c, "text") for c in w.cget("columns"))
            for figlio in w.winfo_children():
                visita(figlio)

        visita(en.root)
        scritte += [en.status_var.get(), en.batch_status_var.get(), en.import_tip.testo]
        # "ℹ" per Python e' una lettera: contano solo quelle dell'alfabeto latino.
        italiane = [s for s in scritte if any(c.isascii() and c.isalpha() for c in s) and s not in inglesi
                    and not any(m.fullmatch(s) for m in modelli)]
        assert not italiane, italiane
        assert en.lingua_combo.get() in ("Automatic", "Italiano", "English"), en.lingua_combo.get()
        with open(os.path.join(os.path.dirname(TARGET), "GUIDE.txt"), encoding="utf-8") as fh:
            assert ft.guida_text() == fh.read(), "in inglese Info mostra una guida diversa da GUIDE.txt"
    finally:
        ft.LINGUA = vera
        if en:
            en.bridge.stop()
            en.root.destroy()
check("finestra in inglese: nessuna scritta italiana", finestra_in_inglese)

print()
if errors:
    print(f"SMOKE TEST FALLITO ({len(errors)}):")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print("SMOKE TEST GUI OK")
