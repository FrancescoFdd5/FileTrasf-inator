"""Verifica che la finestra si ridimensioni correttamente: a ogni dimensione
e in ogni modalita' le sezioni devono restare visibili e dentro la finestra.

    python test-layout.py
"""
import importlib.util
import os
import sys

sys.dont_write_bytecode = True          # niente __pycache__ nella cartella

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "FileTrasf-inator.py")

spec = importlib.util.spec_from_file_location("ft", TARGET)
ft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ft)

errors = []


def fail(msg):
    errors.append(f"[{ft.LINGUA}] {msg}")
    print(f"  FAIL {msg}")


def misura(w):
    """Altezza e bordo inferiore di un widget rispetto alla finestra."""
    return w.winfo_height(), w.winfo_rooty() - app.root.winfo_rooty() + w.winfo_height()


def verifica(etichetta, larghezza, altezza, modalita, scheda):
    app.operation.set(modalita)
    app._toggle_operation()
    app.notebook.select(scheda)
    app.root.geometry(f"{larghezza}x{altezza}")
    app.root.update()
    app.root.update_idletasks()

    win_h = app.root.winfo_height()
    win_w = app.root.winfo_width()

    sezioni = {"schede": app.notebook, "log": app.log_frame, "area log": app.log_area}
    if modalita == "download" and scheda is app.tab_single:
        sezioni["riquadro op"] = app.single_op
        sezioni["lista file"] = app.file_tree

    # altezza minima sotto la quale la sezione e' di fatto inservibile
    minimi = {"schede": 120, "log": 70, "area log": 45, "lista file": 40, "riquadro op": 80}

    problemi = []
    for nome, widget in sezioni.items():
        h, bordo = misura(widget)
        if h <= 1:
            problemi.append(f"{nome} ha altezza {h}")
        elif bordo > win_h + 2:
            problemi.append(f"{nome} sborda di {bordo - win_h}px")
        elif h < minimi.get(nome, 0):
            problemi.append(f"{nome} schiacciato a {h}px (minimo {minimi[nome]})")

    if win_w < 100:
        problemi.append(f"larghezza anomala: {win_w}")

    if problemi:
        fail(f"{etichetta}: " + "; ".join(problemi))
    else:
        dettaglio = " | ".join(f"{n}={misura(w)[0]}px" for n, w in sezioni.items())
        print(f"  ok   {etichetta:<34} {dettaglio}")


# Stesse prove in tutte e due le lingue: le scritte inglesi hanno lunghezze
# diverse da quelle italiane, e la finestra si dimensiona su quello che c'e'
# dentro. Una App per volta: le variabili Tk senza padrone finiscono nella
# prima finestra aperta.
for lingua in ("it", "en"):
    ft.LINGUA = lingua
    app = ft.App()
    app.root.update_idletasks()
    print(f"=== Lingua: {lingua} ===")
    print(f"Dimensione naturale: {app.root.winfo_reqwidth()}x{app.root.winfo_reqheight()}")
    print(f"Minimo impostato:    {app.root.minsize()}")
    print()

    # Il caso "minimo" usa il minimo che dichiara il programma, non un numero
    # scritto qui: se un domani la finestra cresce di una riga e il minimo viene
    # alzato, questo test deve continuare a controllare il minimo VERO.
    MIN_W, MIN_H = app.root.minsize()

    casi = [
        ("minimo, upload", MIN_W, MIN_H),
        ("minimo, download", MIN_W, MIN_H),
        ("medio, upload", 1000, 840),
        ("medio, download", 1000, 840),
        ("largo, upload", 1900, 1000),
        ("largo, download", 1900, 1000),
        ("stretto e alto", 800, 1200),
        ("largo e basso", 1600, 600),
    ]
    for etichetta, w, h in casi:
        modalita = "download" if "download" in etichetta else "upload"
        verifica(f"singolo / {etichetta}", w, h, modalita, app.tab_single)

    print()
    for etichetta, w, h in [("minimo", MIN_W, MIN_H), ("medio", 1000, 840), ("largo", 1900, 1000)]:
        verifica(f"multi / {etichetta}", w, h, "upload", app.tab_batch)

    print()
    # Passare da una scheda all'altra e da upload a download non deve rompere nulla
    for _ in range(3):
        for scheda in (app.tab_single, app.tab_batch):
            for modalita in ("upload", "download"):
                app.operation.set(modalita)
                app._toggle_operation()
                app.notebook.select(scheda)
                app.root.update_idletasks()
    app.root.geometry("1000x840")
    app.root.update()
    h_log = app.log_frame.winfo_height()
    if h_log <= 30:
        fail(f"dopo vari cambi di scheda il log e' alto {h_log}px")
    else:
        print(f"  ok   {'cambi ripetuti scheda/modalita':<34} log={h_log}px")

    # Il divisorio deve essere trascinabile
    try:
        app.paned.sashpos(0, 300)
        app.root.update_idletasks()
        if abs(app.paned.sashpos(0) - 300) > 60:
            fail(f"divisorio non spostabile: {app.paned.sashpos(0)}")
        else:
            print(f"  ok   {'divisorio trascinabile':<34} sash={app.paned.sashpos(0)}")
    except Exception as e:
        fail(f"divisorio: {type(e).__name__}: {e}")

    app.bridge.stop()
    app.root.destroy()

print()
if errors:
    print(f"TEST LAYOUT FALLITO ({len(errors)}):")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print("TEST LAYOUT OK")
