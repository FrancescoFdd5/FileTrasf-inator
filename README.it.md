# FileTrasf-inator

**Italiano** · [English](README.md)

Copia file fra il PC e i dispositivi di rete via **SCP su SSH**: immagini IOS,
configurazioni, licenze. Su un solo apparato o su una lista di apparati in coda,
uno dopo l'altro.

E' un programma con interfaccia grafica, scritto in Python, distribuito come un
unico eseguibile per Windows che non va installato.

**[⬇ Scarica l'ultima versione](https://github.com/FrancescoFdd5/FileTrasf-inator/releases/latest)**

---

## Indice

- [Cosa fa](#cosa-fa)
- [Download e avvio](#download-e-avvio)
- [Piattaforme supportate](#piattaforme-supportate)
- [Come si usa](#come-si-usa)
  - [La finestra e i parametri](#la-finestra-e-i-parametri)
  - [Un solo dispositivo](#un-solo-dispositivo)
  - [Piu' dispositivi in coda](#piu-dispositivi-in-coda)
  - [Verifica del checksum](#verifica-del-checksum)
  - [Profili](#profili)
  - [Lingua](#lingua)
- [Cosa cambia sull'apparato](#cosa-cambia-sullapparato)
- [Velocita' di trasferimento](#velocita-di-trasferimento)
- [Dove finiscono profili e log](#dove-finiscono-profili-e-log)
- [Sicurezza](#sicurezza)
- [Limiti noti](#limiti-noti)
- [Risoluzione dei problemi](#risoluzione-dei-problemi)
- [Sviluppo](#sviluppo)
  - [Eseguire dai sorgenti](#eseguire-dai-sorgenti)
  - [Test](#test)
  - [Creare l'eseguibile](#creare-leseguibile)
  - [Architettura](#architettura)
  - [Struttura del repository](#struttura-del-repository)
  - [Nuova versione](#nuova-versione)
- [Documentazione](#documentazione)
- [Autore](#autore)

---

## Cosa fa

- **Upload e download via SCP** verso switch, router, firewall e server Linux.
- **Due modalita'**: un singolo dispositivo, oppure una coda di dispositivi con
  le stesse credenziali e lo stesso file.
- **Test connessione** prima di toccare qualunque cosa: apre la sessione SSH,
  entra in enable, controlla che il server SCP sia attivo e, su Cisco IOS e
  IOS-XE, che ci sia la AAA authorization. Alla fine elenca i file presenti
  sull'apparato.
- **Nessuna modifica senza conferma**: se manca il server SCP o la AAA
  authorization, il programma chiede prima di configurarli. A fine lavoro puo'
  togliere quello che ha aggiunto.
- **Controllo dello spazio libero** prima di un upload, sul filesystem dove
  finira' davvero il file.
- **Verifica del checksum** (md5 o sha512) con l'hash pubblicato dal vendor: in
  upload lo calcola l'apparato, in download il programma sulla copia salvata.
- **Download senza sorprese**: il file si scarica come `<nome>.part` e prende il
  suo nome solo a trasferimento riuscito, cosi' un file gia' presente con lo
  stesso nome sopravvive a un errore.
- **Upload interrotto**: dove la piattaforma lo permette il programma propone di
  cancellare dall'apparato il file incompleto; altrove il log dice quale file
  togliere a mano.
- **Compatibile con gli apparati a sessione SSH singola** (per esempio Catalyst
  C1000): la sessione CLI e quella SCP non sono mai aperte insieme.
- **Profili di connessione** per non riscrivere ogni volta host e parametri. Le
  password non vengono mai salvate.
- **Log** a video e su file, uno al giorno, mai cancellati dal programma.
- **Italiano o inglese**: parte nella lingua di Windows, e si puo' cambiare.
- **Avanzamento sull'icona** nella barra delle applicazioni di Windows: si
  riempie man mano, diventa gialla se c'e' qualcosa da controllare e rossa se
  qualcosa non e' andato a buon fine.

---

## Download e avvio

1. Dalla pagina [Releases](https://github.com/FrancescoFdd5/FileTrasf-inator/releases)
   scaricare `FileTrasf-inator-v<versione>.exe`.
2. Avviarlo con un doppio click.

Non va installato, non chiede diritti di amministratore e non richiede Python. Sul
PC non lascia niente a parte i propri profili e log.

L'eseguibile non e' firmato digitalmente: al primo avvio Windows SmartScreen puo'
mostrare un avviso. Ogni release riporta lo SHA256 del file; per controllare di
avere proprio quello pubblicato:

```powershell
Get-FileHash .\FileTrasf-inator-v*.exe -Algorithm SHA256
```

### Cosa serve sull'apparato

- raggiungibile in SSH dal PC, sulla porta 22
- un utente con privilegi sufficienti, di norma privilege 15

Non serve preparare altro: sulle piattaforme Cisco il programma controlla da solo
se il server SCP e' attivo e propone di attivarlo.

---

## Piattaforme supportate

Il trasferimento SCP e' identico su tutte le piattaforme. Cambia quello che il
programma sa fare con la CLI dell'apparato:

| Device type | Piattaforma | Attiva il server SCP | AAA authorization | Elenco file | Cancella file incompleto | Checksum in upload | File system proposti |
|---|---|:---:|:---:|:---:|:---:|:---:|---|
| `cisco_ios` | Cisco IOS / IOS-XE | ✓ | ✓ | ✓ | ✓ | ✓ | `flash:` `bootflash:` `slot0:` `disk0:` `system:` |
| `cisco_xe` | Cisco IOS-XE | ✓ | ✓ | ✓ | ✓ | ✓ | `flash:` `bootflash:` `slot0:` `disk0:` `system:` |
| `cisco_nxos` | Cisco NX-OS | ✓ | — | ✓ | ✓ | ✓ | `bootflash:` `volatile:` `logflash:` |
| `cisco_asa` | Cisco ASA | ✓ | — | ✓ | ✓ | ✓ | `disk0:` `disk1:` `flash:` |
| `huawei` | Huawei VRP | — | — | ✓ | — | — | `flash:` `cfcard:` |
| `huawei_vrpv8` | Huawei VRP v8 | — | — | ✓ | — | — | `flash:` `cfcard:` |
| `hp_procurve` | HP ProCurve | — | — | ✓ | — | — | `flash:` `/` |
| `hp_comware` | HP Comware | — | — | ✓ | — | — | `flash:/` `cf:/` |
| `aruba_osswitch` | Aruba OS-Switch | — | — | ✓ | — | — | `flash:` `/` |
| `juniper_junos` | Juniper Junos | — | — | ✓ | — | — | `/var/tmp/` `/var/home/` `/config/` |
| `linux` | Linux | — | — | ✓ | ✓ | ✓ | `/tmp/` `/var/tmp/` `/home/` |
| `generic` | qualunque server SCP | — | — | — | — | — | `flash:` `/tmp/` |

- Sulle piattaforme senza ✓ nella colonna "Attiva il server SCP" il programma
  **non manda nessun comando di configurazione**: il server SCP deve essere gia'
  attivo. E' una scelta voluta: mandare a un apparato in produzione un comando
  non verificato costa piu' di una verifica saltata.
- In modalita' `generic` non c'e' nessuna sessione CLI: solo il trasferimento
  SCP, senza elenco dei file (il nome remoto si scrive a mano).
- Il campo Device type accetta anche gli altri device type di
  [netmiko](https://github.com/ktbyers/netmiko/blob/develop/PLATFORMS.md), ma
  quelli che non compaiono in tabella vengono trattati come `generic`.
- La verifica del checksum in **download** funziona su tutte le piattaforme,
  perche' il conto lo fa il programma sulla copia salvata sul PC.

---

## Come si usa

La guida completa e' in [GUIDA.txt](GUIDA.txt) ([GUIDE.txt](GUIDE.txt) in
inglese), la stessa che il programma mostra con il pulsante **Info**.

### La finestra e i parametri

- **In alto**: credenziali e parametri, validi per entrambe le schede.
- **Al centro**: le schede *Singolo dispositivo* e *Multi-dispositivo*.
- **In basso**: il log, con quello che il programma sta facendo. Il divisorio fra
  schede e log si trascina col mouse.

| Campo | Significato | Valore di partenza |
|---|---|---|
| Profilo | richiama un set di parametri salvato | — |
| Username | utente SSH dell'apparato | — |
| Password | la sua password, mai salvata su disco | — |
| Enable PW | password di enable, se diversa da quella di login | vuoto = password di login |
| Device type | che tipo di apparato e', cioe' come il programma deve parlargli | `cisco_ios` |
| File system | dove stanno i file sull'apparato (obbligatorio) | dipende dal device type |
| Buffer SCP | quanti KB spedire per volta, da 8 a 8192 | 128 |
| Timeout | secondi di attesa prima di dichiarare fallita la connessione, da 5 a 300 | 30 |

I pulsanti **i** accanto a Device type e Buffer SCP aprono le spiegazioni di
dettaglio.

### Un solo dispositivo

1. Scrivere l'**Host** (nome DNS o indirizzo IP) e premere **Test connessione**.
   La sezione del trasferimento si attiva solo dopo un test riuscito; cambiando
   un parametro di connessione il test va rifatto.
2. Scegliere **Upload** o **Download**.
   - *Upload*: "File locale" e' il file sul PC; "Nome remoto" e' come si
     chiamera' sull'apparato (vuoto = stesso nome). Puo' indicare anche un altro
     filesystem, per esempio `usbflash0:immagine.bin`.
   - *Download*: l'elenco dei file dell'apparato e' gia' li', basta selezionarne
     uno ("Aggiorna elenco" lo rilegge). "Salva in" e' la cartella del PC.
3. Premere **Avvia**. La barra mostra l'avanzamento; **Annulla** ferma tutto,
   anche se premuto prima che il trasferimento vero e proprio sia partito.

Finito il trasferimento la sessione resta aperta: si possono fare piu'
trasferimenti di fila senza rifare il test. **Disconnetti** chiude la sessione e
rimette a posto la configurazione che era stata cambiata.

### Piu' dispositivi in coda

1. Elencare gli host nel riquadro a sinistra, uno per riga, oppure premere
   **Importa da file...**. **Svuota** cancella l'elenco.
2. Scegliere le opzioni:
   - *Abilita SCP server se assente* e *Applica AAA authorization se assente*: in
     coda non compaiono finestre di conferma, queste spunte **sono** la risposta.
     Se sono tolte, un apparato senza SCP attivo viene saltato con un errore.
   - *Ripristina la configurazione a fine trasferimento*: toglie dall'apparato
     quello che il programma ha aggiunto.
   - *Prosegui con gli altri dispositivi in caso di errore*: se e' tolta, il primo
     errore ferma la coda.
   - *Verifica il checksum*: vedi la sezione qui sotto.
3. Scegliere Upload o Download, compilare i campi e premere **Avvia coda**.
   **Ferma** annulla il trasferimento in corso e salta gli apparati rimanenti.

Il **Riepilogo** mostra una riga per apparato:

| Stato | Colore | Significato |
|---|---|---|
| OK | verde | tutto a posto |
| ATTENZIONE | giallo | il file e' passato, ma resta qualcosa da controllare: checksum non verificato, ripristino della configurazione non riuscito, oppure l'apparato ha chiuso la sessione prima di confermare di aver scritto il file |
| ERRORE | rosso | non e' andato a buon fine, col motivo accanto |

In download i file vengono salvati come `<host>_<nomefile>`, cosi' apparati
diversi non si sovrascrivono a vicenda. Se nella cartella ci sono gia' file con
quei nomi, il programma chiede prima di partire se sovrascriverli.

#### Formato del file con l'elenco host

Testo semplice, un host per riga:

```text
# sede A
10.0.0.1
10.0.0.2
sw-core-01.azienda.local

# sede B
192.168.10.5
```

- righe vuote e righe che iniziano con `#` vengono ignorate
- gli spazi a inizio e fine riga vengono tolti
- un host ripetuto viene preso una volta sola
- la riga viene letta **intera**: un file a piu' colonne non va bene
- niente utente e password nel file: valgono quelli dei campi in alto
- quello che si importa si aggiunge alla lista gia' presente

### Verifica del checksum

SCP segnala gli errori di trasporto, ma non tutto il resto: un file troncato da
una flash piena, scritto male o sbagliato gia' in partenza arriva a fine
trasferimento senza che nessuno protesti, e il problema salta fuori al reload.

Spuntando **Verifica il checksum** e incollando nel campo **Hash atteso** l'hash
che il vendor pubblica accanto al file (md5 di norma, sha512 se il vendor da'
quello), a fine trasferimento il programma controlla che il file sia quello
giusto. L'hash si incolla tale e quale: spazi, a capo e maiuscole li sistema il
programma.

- **In upload** l'hash lo calcola l'apparato sul file che ha davvero a bordo:

  | Piattaforma | Comando |
  |---|---|
  | Cisco IOS / IOS-XE, ASA | `verify /md5 flash:immagine.bin <hash>` |
  | Cisco NX-OS | `show file bootflash:immagine.bin md5sum` |
  | Linux | `md5sum /tmp/immagine.bin` |

  Sulle altre piattaforme la spunta non si puo' usare per un upload: il programma
  lo dice prima di partire.
- **In download** l'hash lo calcola il programma sulla copia salvata sul PC: e'
  quella che si usera', ed e' quella che conta.

L'esito finisce sulla riga di stato: "Completato — checksum md5 OK", oppure in
rosso "Trasferito, ma il checksum NON corrisponde". Se la verifica non si e'
potuta fare, o la risposta dell'apparato non si capisce, il programma non lo fa
passare per verificato: la riga comincia con ⚠ e l'icona diventa gialla.

Con la spunta attiva e il campo vuoto, o con dentro qualcosa che non e' un hash,
il programma lo dice e non parte: meglio accorgersene subito che dopo dieci
minuti di upload. La verifica costa tempo, perche' l'apparato deve rileggersi
tutto il file: su un'immagine da qualche centinaio di MB possono volerci minuti.

### Profili

**Salva** memorizza host, utente, device type, file system, buffer e timeout.
Il nome e' quello del profilo scelto nella tendina, oppure l'host se non ne e'
scelto nessuno; se il profilo esiste gia', prima di riscriverlo il programma
chiede conferma. Le password non vengono salvate: vanno ridigitate a ogni avvio.
**Elimina** toglie il profilo scelto, dopo una conferma.

### Lingua

Il programma parla italiano o inglese. Senza una scelta fatta a mano parte nella
lingua di Windows: in italiano se Windows e' in italiano, in inglese con
qualunque altra lingua.

La tendina **Lingua** in fondo alla finestra, accanto a **Info**, la cambia:
*Automatica* segue la lingua di Windows, *Italiano* ed *English* la fissano. La
scelta resta salvata e vale dal prossimo avvio del programma. Anche la guida c'e'
nelle due lingue: **Info** mostra quella della lingua in uso.

---

## Cosa cambia sull'apparato

Su Cisco, e **solo se l'operatore acconsente**, il programma puo' aggiungere il
comando che accende il server SCP:

| Piattaforma | Comando aggiunto | Comando di ripristino |
|---|---|---|
| Cisco IOS / IOS-XE | `ip scp server enable` | `no ip scp server enable` |
| Cisco NX-OS | `feature scp-server` | `no feature scp-server` |
| Cisco ASA | `ssh scopy enable` | `no ssh scopy enable` |

e, solo su IOS / IOS-XE, la riga `aaa authorization exec default local`, che e'
l'altro requisito perche' SCP funzioni. `aaa new-model` non viene mai configurato
dal programma: se manca, il log dice cosa scrivere a mano.

- Se l'apparato rifiuta uno di questi comandi (di solito per un utente senza
  privilegi sufficienti), il programma lo scrive nel log e non lo conta come
  applicato.
- Con il ripristino attivo, alla disconnessione viene tolto solo quello che era
  stato aggiunto: se una riga c'era gia' prima, resta. Se il ripristino non
  riesce, il log dice cosa e' rimasto a bordo.
- Il programma **non salva mai la configurazione**: nessun `write memory`. Quello
  che aggiunge vive finche' non si riavvia l'apparato.
- Chiudendo la finestra con un trasferimento in corso il programma chiede
  conferma; se si esce, annulla il trasferimento, rimette a posto la
  configurazione e solo dopo chiude.

---

## Velocita' di trasferimento

Un trasferimento lentissimo dipende quasi sempre dalla finestra TCP/SSH
dell'apparato, non dal programma. La regola e': **buffer SCP <= window dello
switch**. Nel dubbio, 128 KB va bene nella maggior parte dei casi.

Lato switch Cisco:

```text
! IOS-XE 17.2.1 e successivi (C9200, C9300, ...): un solo comando
switch(config)# ip ssh bulk-mode 131072

! IOS-XE 16.6.1 - 17.2.0 e IOS classic 15.x: due comandi accoppiati
switch(config)# ip ssh window-size 65535
switch(config)# ip tcp window-size 65535

! per vedere la configurazione attuale
switch# show run all | include tcp window
switch# show run all | include ssh window
switch# show run all | include ssh bulk
```

Da IOS-XE 17.10.1 `ip ssh bulk-mode` e' abilitato di default a 128 KB. Il
pulsante **i** accanto al campo Buffer SCP riporta gli stessi dettagli.

---

## Dove finiscono profili e log

| Cosa | Dove |
|---|---|
| File scaricati | la cartella indicata in "Salva in" |
| Profili | `%USERPROFILE%\.filetrasf-inator\profili.json` |
| Log su file | `%USERPROFILE%\.filetrasf-inator\log\filetrasf-inator-AAAAMMGG.log` |
| Lingua scelta | `%USERPROFILE%\.filetrasf-inator\impostazioni.json` |

Il log su file e' uno al giorno e tutte le sessioni dello stesso giorno finiscono
nello stesso file. Il pulsante **Apri cartella log** lo apre direttamente.
**Pulisci** svuota il log a video, non quello su file. I log non vengono mai
cancellati dal programma: sono la traccia di quello che e' stato fatto agli
apparati.

---

## Sicurezza

- **Password**: non vengono mai salvate, ne' nei profili ne' nei log. Un test
  automatico controlla che la password non finisca mai nel log.
- **Host key SSH**: il programma accetta la chiave dell'apparato senza
  verificarla (`AutoAddPolicy` di Paramiko). E' una scelta di progetto: va usato
  su reti di gestione di cui ci si fida.
- **Autenticazione**: solo utente e password, niente chiavi SSH.
- **Configurazione**: nessun comando di configurazione senza conferma, nessun
  `write memory`, comandi di configurazione solo sulle piattaforme dove la
  sintassi e' certa.
- **Linux**: nomi e percorsi passati alla shell vengono quotati, cosi' un file
  chiamato `x;reboot` non diventa un secondo comando.

---

## Limiti noti

- SSH solo sulla porta 22.
- Solo autenticazione con utente e password.
- La host key dell'apparato non viene verificata.
- Attivazione automatica del server SCP solo su Cisco; sulle altre piattaforme
  deve essere gia' attivo.
- Il buffer SCP non si regola da solo: lo sceglie l'operatore.
- L'eseguibile e' solo per Windows. Dai sorgenti il codice evita le parti
  specifiche di Windows (avanzamento sull'icona, apertura della cartella log), ma
  e' provato solo su Windows.

---

## Risoluzione dei problemi

| Messaggio o sintomo | Causa e rimedio |
|---|---|
| "Authentication failed" | utente o password errati, oppure l'utente non e' abilitato all'accesso SSH sull'apparato |
| "Privilege denied" durante il trasferimento | manca la AAA authorization: rifare il test connessione e accettare quando il programma propone di sistemarla. L'apparato rifiuta prima di ricevere il file: a bordo non cambia niente, e un file con quel nome che c'era gia' resta com'era |
| Il test connessione va in timeout | l'apparato non risponde in SSH: verificare raggiungibilita', ACL sulla vty e che SSH sia attivo. Alzare il Timeout serve solo con apparati lenti |
| Trasferimento lentissimo | finestra TCP/SSH dell'apparato: vedi [Velocita' di trasferimento](#velocita-di-trasferimento) |
| Spazio insufficiente | cancellare qualcosa dalla flash e riprovare |
| Trasferimento interrotto a meta' | in download non resta nessun file troncato sul PC; in upload il programma propone di cancellare il file incompleto, oppure il log dice quale togliere a mano |
| "L'apparato ha rifiutato l'abilitazione dell'SCP server" | di solito l'utente non ha i privilegi per la configurazione (serve privilege 15); il log riporta la risposta dell'apparato |
| "Completato senza conferma finale dell'apparato" | l'apparato ha chiuso la sessione appena ricevuto l'ultimo byte. Il file di solito e' a posto, ma per esserne certi serve la verifica del checksum |
| "Checksum md5 NON corrispondente" | il file a bordo non ha l'hash atteso: va ritrasferito. Prima controllare di aver incollato l'hash della versione giusta |
| "Esito della verifica non riconosciuto" | di solito l'apparato non conosce l'algoritmo scelto: riprovare con md5 |
| La sezione trasferimento resta grigia | si attiva solo dopo un test connessione riuscito |

Il log su file e' il primo posto dove guardare quando un trasferimento non e'
andato come doveva.

---

## Sviluppo

### Eseguire dai sorgenti

Requisiti:

- Windows con Python 3.10 o superiore
  ([python.org](https://www.python.org/downloads/), spuntando "Add python.exe
  to PATH")
- le librerie `netmiko`, `scp` e `paramiko`: le versioni con cui passano i test
  sono netmiko 4.7.0, scp 0.15.0, paramiko 4.0.0

```powershell
git clone https://github.com/FrancescoFdd5/FileTrasf-inator.git
cd FileTrasf-inator
py -3 -m pip install netmiko==4.7.0 scp==0.15.0 paramiko==4.0.0
py -3 FileTrasf-inator.py
```

In alternativa basta un doppio click su `FileTrasf-inator.bat`, che trova Python,
installa le librerie solo se mancano e avvia il programma. Dietro un proxy
aziendale puo' servire `pip install --proxy http://proxy:porta ...`.

### Test

Nessun test richiede un dispositivo di rete:

```powershell
py -3 FileTrasf-inator.py --selftest
py -3 test-logica.py
py -3 test-gui.py
py -3 test-layout.py
py -3 test-scp.py
```

| Test | Cosa controlla |
|---|---|
| `--selftest` | funzioni interne: lettura dei `dir` dei vari apparati, riconoscimento dei rifiuti della CLI, esito della verifica del checksum, nomi riservati di Windows, coerenza della tabella comandi, versione riportata nelle due guide, in LEGGIMI e nel launcher, fine riga CRLF dei `.bat` |
| `test-logica.py` | logica CLI su una sessione simulata, compresa una coda completa con worker SCP e ripristino finti; che la password non finisca mai nel log; che ogni testo a video abbia la sua traduzione inglese e che nessuna frase italiana sfugga a `tr()` |
| `test-gui.py` | costruzione dell'interfaccia, legami fra i widget delle due schede, flussi di trasferimento con controfigure, la finestra costruita in inglese senza scritte italiane, la tendina della lingua |
| `test-layout.py` | ridimensionamento della finestra e divisorio trascinabile, in tutte e due le lingue |
| `test-scp.py` | trasferimenti SCP veri su un server SSH di prova locale (`127.0.0.1`), compresi download troncati, annullati e file vuoti |

`Esegui-test.bat` li lancia tutti e cinque. `test-gui.py` e `test-layout.py`
hanno bisogno di una sessione grafica (Tk). I quattro `test-*.py` accettano come
argomento il percorso del sorgente da esaminare: si puo' guastare apposta una
copia e controllare che la suite se ne accorga. Copiando il sorgente in un'altra
cartella, `GUIDA.txt`, `GUIDE.txt` e `scp.ico` vanno copiati accanto.

### Creare l'eseguibile

Doppio click su `Crea-build.bat`, dalla cartella principale del progetto. Lo
script:

1. legge il numero di versione da `version.txt`
2. controlla che coincida con `__version__` dentro `FileTrasf-inator.py`
3. controlla che ci siano `GUIDA.txt`, `GUIDE.txt` e `scp.ico`
4. esegue i cinque test e si ferma se uno fallisce
5. installa PyInstaller 6.22.0 se manca e stampa le versioni delle librerie che
   finiscono nell'exe
6. compila `build\FileTrasf-inator-v<versione>.exe` con dentro guide e icona,
   lasciando fuori le librerie che il programma non usa (circa 4 MB su 20:
   l'elenco e il perche' sono commentati nello script)

I file di lavoro di PyInstaller vanno in `%TEMP%` e vengono rimossi a fine
compilazione. Lo script rifiuta di partire da una copia che sta dentro `build\`
o `archivio_versioni\`. Gli eseguibili non stanno nel repository: vengono
pubblicati nelle [Releases](https://github.com/FrancescoFdd5/FileTrasf-inator/releases),
con lo SHA256 nelle note.

### Architettura

Il programma e' un unico sorgente, `FileTrasf-inator.py`:

- **Netmiko** gestisce la sessione CLI: test connessione, enable, verifica e
  abilitazione del server SCP, verifica AAA, elenco dei file, ripristino della
  configurazione, verifica del checksum.
- **Paramiko + scp** gestiscono il trasferimento puro, senza shell interattiva,
  su un solo canale SSH.
- Le due sessioni **non sono mai aperte contemporaneamente**: la CLI viene chiusa
  prima di aprire quella SCP e riaperta subito dopo. E' quello che rende il
  programma compatibile con gli apparati a sessione singola.
- I comandi per piattaforma stanno in un'unica tabella, `DEVICE_COMMANDS`: dove
  la sintassi non e' certa la voce resta vuota e il programma non manda niente.
- Tutta la comunicazione dai thread di lavoro verso l'interfaccia passa da un
  ponte a coda (`UIBridge`): nessun widget Tk viene toccato fuori dal thread
  principale.
- Ogni sessione SSH aperta dal programma viene chiusa dal programma, anche
  quando qualcosa va storto: su un apparato a sessione singola una SSH lasciata
  appesa occuperebbe l'unica vty.
- I testi a video passano da `tr()`, che li cerca nel dizionario `INGLESE`: la
  chiave e' la frase italiana, cosi' il codice si legge ancora come prima. La
  lingua si decide una volta sola, all'avvio.

I dettagli e i motivi delle scelte meno ovvie sono in [LEGGIMI.txt](LEGGIMI.txt).

### Struttura del repository

| File | Contenuto |
|---|---|
| `FileTrasf-inator.py` | il programma |
| `FileTrasf-inator.bat` | avvio dai sorgenti |
| `GUIDA.txt` | guida d'uso, inclusa nell'exe e mostrata dal pulsante Info |
| `GUIDE.txt` | la stessa guida in inglese, inclusa nell'exe |
| `LEGGIMI.txt` | note di progetto: test, compilazione, scelte tecniche |
| `scp.ico` | icona dell'exe e delle finestre (sette misure, da 16 a 256 px) |
| `version.txt` | numero della versione corrente |
| `Esegui-test.bat` | lancia i cinque test |
| `Crea-build.bat` | crea l'eseguibile |
| `test-*.py` | test |
| `CLAUDE.md` | regole di lavoro per chi modifica il codice con Claude Code |
| `README.md`, `README.it.md` | questa pagina, in inglese e in italiano |

### Nuova versione

Il numero di versione e' scritto in sei posti: `version.txt`, la riga
`__version__` del sorgente, l'intestazione di `GUIDA.txt`, `GUIDE.txt` e
`LEGGIMI.txt` e il titolo di `FileTrasf-inator.bat`. `Crea-build.bat` si ferma se
i primi due sono diversi e il selftest fallisce se uno degli altri quattro resta
indietro. La
procedura completa e' nella sezione NUOVA VERSIONE di [LEGGIMI.txt](LEGGIMI.txt).

---

## Documentazione

- [GUIDA.txt](GUIDA.txt): guida d'uso, la stessa del pulsante Info.
- [GUIDE.txt](GUIDE.txt): la guida d'uso in inglese.
- [LEGGIMI.txt](LEGGIMI.txt): note di progetto per chi modifica il codice.
- [CLAUDE.md](CLAUDE.md): regole di lavoro per le modifiche fatte con Claude Code.

---

## Autore

**Console di Spilamberto**
