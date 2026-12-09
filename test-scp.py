"""Test end-to-end del trasferimento: server SSH+SCP finto in-process.
Esercita TransferWorker su un socket reale, con SCPClient reale.
Non serve nessun dispositivo: il "device" gira dentro il test su 127.0.0.1.

    python test-scp.py
"""
import importlib.util
import logging
import os
import shutil
import socket
import sys
import tempfile
import threading

import paramiko

sys.dont_write_bytecode = True          # niente __pycache__ nella cartella

# Le chiusure brusche sono volute (il "device" strappa la TCP apposta) e
# paramiko le riporterebbe a video come "Socket exception": in un test che
# passa, righe cosi' fanno pensare a un fallimento. Le asserzioni guardano il
# comportamento, non i log.
logging.getLogger("paramiko").setLevel(logging.CRITICAL)

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "FileTrasf-inator.py")

spec = importlib.util.spec_from_file_location("ft", TARGET)
ft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ft)

errors = []
USER, PASS = "tecnico", "segreta"


def check(label, fn):
    try:
        fn()
        print(f"  ok   {label}")
    except Exception as e:
        errors.append(f"{label}: {type(e).__name__}: {e}")
        print(f"  FAIL {label}: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()


class Handler(paramiko.ServerInterface):
    def __init__(self):
        self.command = None
        self.event = threading.Event()

    def check_auth_password(self, username, password):
        if username == USER and password == PASS:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        if kind == "session":
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        self.command = command.decode()
        self.event.set()
        return True


class FakeDevice:
    """Server SSH minimale che implementa il protocollo scp -t / -f.

    Con abrupt=True chiude la sessione appena finiti i dati, come fanno
    alcuni apparati: serve a verificare che il programma non scambi quella
    chiusura per un errore. Con tronca=N, in download, annuncia il file intero
    ma ne manda solo N byte e poi sparisce.
    """

    def __init__(self, payload=b"", abrupt=False, tronca=None, rifiuta=None):
        self.payload = payload          # contenuto servito in download
        self.received = None            # contenuto ricevuto in upload
        self.received_name = None
        self.command = None
        self.abrupt = abrupt
        self.tronca = tronca
        # In upload: messaggio con cui rifiutare il comando scp prima di
        # ricevere il file, come "Privilege denied" quando manca la AAA.
        self.rifiuta = rifiuta
        self.killed = False             # strappato apposta da kill(): niente traceback
        self.transport = None
        self.client_sock = None
        self.host_key = paramiko.RSAKey.generate(2048)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        try:
            client, _ = self.sock.accept()
            self.client_sock = client
            transport = paramiko.Transport(client)
            self.transport = transport
            transport.add_server_key(self.host_key)
            handler = Handler()
            transport.start_server(server=handler)
            channel = transport.accept(20)
            if channel is None:
                return
            handler.event.wait(20)
            self.command = handler.command

            if " -t " in self.command:
                self._recv_file(channel)
            elif " -f " in self.command:
                self._send_file(channel)

            # In entrambi i casi il protocollo scp e' stato completato: la
            # differenza sta solo in come viene smontata la sessione.
            if self.abrupt:
                # il device stacca la TCP sotto il transport appena scritto il
                # file: e' la chiusura rude, senza commiati a livello SSH
                try:
                    client.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                client.close()
                self.sock.close()
            else:
                # chiusura educata: il canale manda EOF, il transport resta
                # in piedi finche' non chiude il client (poi ci pensa stop())
                channel.close()
        except Exception:
            if not self.killed:
                import traceback
                traceback.print_exc()

    def _target_name(self):
        """Nome di destinazione secondo la semantica di scp reale: conta
        l'argomento di -t, non il nome nel record C."""
        target = self.command.split(" -t ", 1)[1].strip().strip("'\"")
        if target and not target.endswith(("/", ":")):
            return target.replace("\\", "/").rsplit("/", 1)[-1]
        return None

    def _recv_file(self, channel):
        if self.rifiuta:
            channel.sendall(b"\x01" + self.rifiuta.encode() + b"\n")
            return
        channel.sendall(b"\x00")                 # pronto
        header = b""
        while not header.endswith(b"\n"):
            chunk = channel.recv(1)
            if not chunk:
                return
            header += chunk
        # header: "C0644 <size> <name>\n"
        parts = header.decode().strip().split(" ", 2)
        size = int(parts[1])
        self.received_name = self._target_name() or parts[2]
        channel.sendall(b"\x00")

        data = b""
        while len(data) < size:
            chunk = channel.recv(min(65536, size - len(data)))
            if not chunk:
                break
            data += chunk
        self.received = data
        channel.recv(1)                          # \0 di fine dati dal client
        channel.sendall(b"\x00")                 # conferma finale

    def _send_file(self, channel):
        channel.recv(1)                          # \0 del client: pronto
        channel.sendall(f"C0644 {len(self.payload)} img.bin\n".encode())
        channel.recv(1)
        if self.tronca is not None:
            channel.sendall(self.payload[:self.tronca])
            self.kill()                          # sparisce a meta' file
            return
        channel.sendall(self.payload)
        channel.sendall(b"\x00")
        channel.recv(1)                          # conferma del client

    def kill(self):
        """Strappa la connessione TCP senza commiati (device che sparisce)."""
        self.killed = True
        try:
            if self.client_sock:
                self.client_sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.stop()

    def stop(self):
        for closer in (lambda: self.transport and self.transport.close(),
                       self.sock.close):
            try:
                closer()
            except OSError:
                pass


def worker_for(log=None):
    return ft.TransferWorker("127.0.0.1", USER, PASS, 32 * 1024, 15,
                             log or (lambda m: None), lambda pct, txt: None)


def connect_to(worker, device):
    """Come TransferWorker.connect() ma sulla porta effimera del server finto."""
    worker.ssh = paramiko.SSHClient()
    worker.ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    worker.ssh.connect(hostname="127.0.0.1", port=device.port, username=USER,
                       password=PASS, timeout=15, allow_agent=False, look_for_keys=False)
    tr = worker.ssh.get_transport()
    assert tr is not None
    tr.set_keepalive(30)
    return tr


# --- Upload ----------------------------------------------------------------
def upload_reale():
    contenuto = os.urandom(300_000)      # ~300 KB, piu' buffer da 32 KB
    src = os.path.join(tempfile.gettempdir(), "ft_e2e_up.bin")
    with open(src, "wb") as fh:
        fh.write(contenuto)

    device = FakeDevice()
    progressi = []
    w = ft.TransferWorker("127.0.0.1", USER, PASS, 32 * 1024, 15,
                          lambda m: None, lambda pct, txt: progressi.append(pct))
    connect_to(w, device)

    remote, _ = ft.resolve_remote_path("img.bin", "flash:/")
    w.upload(src, remote)
    w.disconnect()
    device.thread.join(20)
    device.stop()

    assert device.received == contenuto, (
        f"byte ricevuti {len(device.received or b'')} invece di {len(contenuto)}")
    assert "flash:/img.bin" in device.command, device.command
    assert device.command.startswith("scp "), device.command
    assert " -t " in device.command, device.command
    assert progressi and progressi[-1] == 100.0, progressi
    os.remove(src)
check("upload reale: byte integri e comando scp -t corretto", upload_reale)


def upload_nome_remoto_diverso():
    src = os.path.join(tempfile.gettempdir(), "ft_e2e_rename.bin")
    with open(src, "wb") as fh:
        fh.write(b"x" * 1024)

    device = FakeDevice()
    w = worker_for()
    connect_to(w, device)
    remote, _ = ft.resolve_remote_path("nuovo-nome.bin", "flash:/")
    w.upload(src, remote)
    w.disconnect()
    device.thread.join(20)
    device.stop()

    assert "flash:/nuovo-nome.bin" in device.command, device.command
    assert device.received_name == "nuovo-nome.bin", device.received_name
    os.remove(src)
check("upload con rinomina sul dispositivo", upload_nome_remoto_diverso)


def upload_prefisso_non_duplicato():
    src = os.path.join(tempfile.gettempdir(), "ft_e2e_pref.bin")
    with open(src, "wb") as fh:
        fh.write(b"y" * 512)

    device = FakeDevice()
    w = worker_for()
    connect_to(w, device)
    # l'utente riscrive il filesystem: non deve diventare flash:/flash:img.bin
    remote, _ = ft.resolve_remote_path("flash:img.bin", "flash:/")
    w.upload(src, remote)
    w.disconnect()
    device.thread.join(20)
    device.stop()

    assert "flash:/flash:" not in device.command, device.command
    assert "flash:img.bin" in device.command, device.command
    os.remove(src)
check("upload: prefisso filesystem non duplicato", upload_prefisso_non_duplicato)


# --- Download --------------------------------------------------------------
def download_reale():
    contenuto = os.urandom(250_000)
    device = FakeDevice(payload=contenuto)
    dest_dir = tempfile.mkdtemp()

    w = worker_for()
    connect_to(w, device)
    remote, local_name = ft.resolve_remote_path("img.bin", "flash:/")
    local_path = os.path.join(dest_dir, local_name)
    w.download(remote, local_path)
    w.disconnect()
    device.thread.join(20)
    device.stop()

    assert " -f " in device.command, device.command
    assert "flash:/img.bin" in device.command, device.command
    with open(local_path, "rb") as fh:
        assert fh.read() == contenuto, "contenuto scaricato diverso"
    shutil.rmtree(dest_dir, ignore_errors=True)
check("download reale: byte integri e comando scp -f corretto", download_reale)


def download_traversal_neutralizzato():
    contenuto = b"z" * 2048
    device = FakeDevice(payload=contenuto)
    dest_dir = tempfile.mkdtemp()

    w = worker_for()
    connect_to(w, device)
    # nome ostile: il file deve restare dentro la cartella scelta
    remote, local_name = ft.resolve_remote_path("flash:/../../../../evil.bin", "flash:/")
    local_path = os.path.join(dest_dir, local_name)
    w.download(remote, local_path)
    w.disconnect()
    device.thread.join(20)
    device.stop()

    assert os.path.dirname(os.path.abspath(local_path)) == os.path.abspath(dest_dir), local_path
    assert local_name == "evil.bin", local_name
    assert os.path.isfile(local_path)
    shutil.rmtree(dest_dir, ignore_errors=True)
check("download: path traversal neutralizzato", download_traversal_neutralizzato)


# --- Chiusura brusca del dispositivo --------------------------------------
def upload_chiusura_brusca():
    """Il device chiude appena ricevuto l'ultimo byte: deve valere come riuscito."""
    contenuto = os.urandom(120_000)
    src = os.path.join(tempfile.gettempdir(), "ft_e2e_abrupt.bin")
    with open(src, "wb") as fh:
        fh.write(contenuto)

    device = FakeDevice(abrupt=True)
    righe = []
    w = ft.TransferWorker("127.0.0.1", USER, PASS, 32 * 1024, 15, righe.append, lambda *a: None)
    connect_to(w, device)
    remote, _ = ft.resolve_remote_path("img.bin", "flash:/")
    w.upload(src, remote)                       # non deve sollevare
    w.disconnect()
    device.thread.join(20)
    device.stop()

    assert device.received == contenuto, "i byte devono essere arrivati tutti"
    assert any("Upload completato" in r for r in righe), righe
    # se l'EOF e' emerso deve essere stato segnalato come avviso, non come errore
    assert not any("✘" in r for r in righe), righe
    os.remove(src)
check("upload + chiusura brusca: riuscito, non errore", upload_chiusura_brusca)


def upload_troncato_resta_errore():
    """Se la sessione cade a meta' dei dati, deve restare un errore.

    Il sabotaggio va agganciato a _progress e non a on_progress: quest'ultima
    passa dal throttle a 0.3s e su localhost verrebbe chiamata a cose fatte.
    """
    contenuto = os.urandom(4_000_000)
    src = os.path.join(tempfile.gettempdir(), "ft_e2e_trunc.bin")
    with open(src, "wb") as fh:
        fh.write(contenuto)

    device = FakeDevice()
    righe = []
    w = worker_for(righe.append)
    connect_to(w, device)

    originale = w._progress
    def sabota(filename, size, sent):
        if sent > size * 0.25:
            device.kill()                       # strappa la TCP a meta' dati
        return originale(filename, size, sent)
    w._progress = sabota

    remote, _ = ft.resolve_remote_path("img.bin", "flash:/")
    try:
        w.upload(src, remote)
        raise AssertionError("un trasferimento troncato non deve passare per riuscito")
    except AssertionError:
        raise
    except Exception:
        assert not w._complete, "_complete non deve essere vero a meta' file"
        # Non basta che sollevi: non deve essere passato dalla tolleranza
        # per la chiusura tardiva, che vale solo a file completo.
        assert not any("chiuso la sessione" in r for r in righe), righe
        assert w.file_accettato, "a bordo c'e' un file incompleto, e il worker non lo sa"
    finally:
        w.disconnect()
        device.stop()
        os.remove(src)
check("upload troncato: resta un errore", upload_troncato_resta_errore)


def upload_rifiutato_prima_del_file():
    """L'apparato rifiuta il comando scp prima di ricevere il file, come fa
    IOS con "Privilege denied" quando manca la AAA. A bordo non e' stato
    scritto niente: un file con quel nome che c'era gia' e' intatto, e il
    worker non deve dire il contrario. Fino alla 5.3.1 il programma proponeva
    di cancellarlo come "file incompleto"."""
    src = os.path.join(tempfile.gettempdir(), "ft_e2e_rifiuto.bin")
    with open(src, "wb") as fh:
        fh.write(b"r" * 1024)

    device = FakeDevice(rifiuta="Privilege denied")
    w = worker_for()
    connect_to(w, device)
    remote, _ = ft.resolve_remote_path("img.bin", "flash:/")
    try:
        w.upload(src, remote)
        raise AssertionError("un upload rifiutato non deve passare per riuscito")
    except AssertionError:
        raise
    except Exception as e:
        assert "Privilege denied" in str(e), repr(e)
        assert not w.file_accettato, "rifiutato prima del file, ma segnato come accettato"
    finally:
        w.disconnect()
        device.thread.join(20)
        device.stop()
        os.remove(src)
check("upload rifiutato prima del file: a bordo non e' cambiato niente", upload_rifiutato_prima_del_file)


def download_chiusura_brusca():
    contenuto = os.urandom(100_000)
    device = FakeDevice(payload=contenuto, abrupt=True)
    dest_dir = tempfile.mkdtemp()

    righe = []
    w = ft.TransferWorker("127.0.0.1", USER, PASS, 32 * 1024, 15, righe.append, lambda *a: None)
    connect_to(w, device)
    remote, local_name = ft.resolve_remote_path("img.bin", "flash:/")
    local_path = os.path.join(dest_dir, local_name)
    w.download(remote, local_path)              # non deve sollevare
    w.disconnect()
    device.thread.join(20)
    device.stop()

    with open(local_path, "rb") as fh:
        assert fh.read() == contenuto, "il file deve essere completo"
    assert any("Download completato" in r for r in righe), righe
    shutil.rmtree(dest_dir, ignore_errors=True)
check("download + chiusura brusca: riuscito, non errore", download_chiusura_brusca)


def download_troncato():
    """Il device sparisce a meta' download: errore, nessun parziale, e il file
    che c'era gia' con quel nome resta com'era."""
    device = FakeDevice(payload=os.urandom(200_000), tronca=50_000)
    dest_dir = tempfile.mkdtemp()
    local_path = os.path.join(dest_dir, "img.bin")
    with open(local_path, "wb") as fh:
        fh.write(b"versione precedente")
    righe = []
    w = worker_for(righe.append)
    connect_to(w, device)
    try:
        w.download("flash:/img.bin", local_path)
        raise AssertionError("un download troncato non deve passare per riuscito")
    except AssertionError:
        raise
    except Exception:
        pass
    finally:
        w.disconnect()
        device.stop()
    with open(local_path, "rb") as fh:
        assert fh.read() == b"versione precedente", "il file precedente e' stato toccato"
    assert os.listdir(dest_dir) == ["img.bin"], os.listdir(dest_dir)
    assert not any("chiuso la sessione" in r for r in righe), righe
    shutil.rmtree(dest_dir, ignore_errors=True)
check("download troncato: errore, file precedente intatto", download_troncato)


def download_annullato():
    """Annulla a meta' download: niente file e niente parziale nella cartella."""
    device = FakeDevice(payload=os.urandom(4_000_000))
    dest_dir = tempfile.mkdtemp()
    w = worker_for()
    connect_to(w, device)
    originale = w._progress
    def annulla(filename, size, sent):
        if sent > size * 0.25:
            w.cancel()
        return originale(filename, size, sent)
    w._progress = annulla
    try:
        w.download("flash:/img.bin", os.path.join(dest_dir, "img.bin"))
        raise AssertionError("download annullato dato per riuscito")
    except InterruptedError:
        pass
    finally:
        w.disconnect()
        device.kill()
    assert os.listdir(dest_dir) == [], os.listdir(dest_dir)
    shutil.rmtree(dest_dir, ignore_errors=True)
check("download annullato: nessun file lasciato", download_annullato)


def download_file_vuoto():
    """Un file da 0 byte sull'apparato si scarica come gli altri."""
    device = FakeDevice(payload=b"")
    dest_dir = tempfile.mkdtemp()
    local_path = os.path.join(dest_dir, "img.bin")
    w = worker_for()
    connect_to(w, device)
    try:
        w.download("flash:/img.bin", local_path)
    finally:
        w.disconnect()
        device.thread.join(20)
        device.stop()
    assert os.path.isfile(local_path) and os.path.getsize(local_path) == 0
    shutil.rmtree(dest_dir, ignore_errors=True)
check("download di un file vuoto: riuscito", download_file_vuoto)


# --- Errori ----------------------------------------------------------------
def password_sbagliata():
    device = FakeDevice()
    w = ft.TransferWorker("127.0.0.1", USER, "sbagliata", 32 * 1024, 5, lambda m: None, lambda *a: None)
    try:
        w.ssh = paramiko.SSHClient()
        w.ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        w.ssh.connect(hostname="127.0.0.1", port=device.port, username=USER,
                      password="sbagliata", timeout=5, allow_agent=False, look_for_keys=False)
        raise AssertionError("doveva fallire l'autenticazione")
    except paramiko.AuthenticationException as e:
        assert "Autenticazione fallita" in ft.friendly_error(e), ft.friendly_error(e)
    finally:
        w.disconnect()
        device.stop()
check("password errata: messaggio leggibile", password_sbagliata)


def host_chiuso():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    porta = s.getsockname()[1]
    s.close()                                  # porta ora chiusa
    w = ft.TransferWorker("127.0.0.1", USER, PASS, 32 * 1024, 3, lambda m: None, lambda *a: None)
    try:
        w.ssh = paramiko.SSHClient()
        w.ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        w.ssh.connect(hostname="127.0.0.1", port=porta, username=USER, password=PASS,
                      timeout=3, allow_agent=False, look_for_keys=False)
        raise AssertionError("doveva fallire la connessione")
    except Exception as e:
        msg = ft.friendly_error(e)
        assert "rifiutata" in msg.lower() or "timeout" in msg.lower(), msg
check("porta chiusa: messaggio leggibile", host_chiuso)


print()
if errors:
    print(f"TEST E2E FALLITO ({len(errors)}):")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print("TEST E2E SCP OK")
