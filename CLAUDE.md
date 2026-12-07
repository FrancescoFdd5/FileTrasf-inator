Regole di lavoro - FileTrasf-inator
===================================

Come va affrontata una modifica a questo progetto. Sono le linee guida di
Andrej Karpathy sugli errori tipici dei modelli linguistici che scrivono
codice (x.com/karpathy/status/2015883857489522876), messe nei termini di
questo programma. Scelgono la prudenza al posto della velocita': per un
refuso in un commento si usa la testa, per il resto valgono.

Prima di toccare un sorgente c'e' il rito della versione: LEGGIMI.txt,
sezione NUOVA VERSIONE. Il numero nuovo lo decide l'utente, non chi scrive
il codice: si chiede e si aspetta la risposta.


1. PENSARE PRIMA DI SCRIVERE
----------------------------

- Dire le ipotesi, non nasconderle. E se restano ipotesi, scriverlo nel
  resoconto: "il formato del dir di NX-OS e' quello documentato, non l'ho
  visto su un Nexus vero" e' un'informazione utile, spacciarlo per fatto no.
- Se la richiesta si legge in due modi, presentarli entrambi invece di
  scegliere in silenzio.
- Se esiste una strada piu' semplice, dirlo, anche quando non e' quella
  chiesta.
- Se qualcosa non torna, fermarsi e dire cosa non torna. Qui le domande
  costano poco: il programma scrive sugli apparati di qualcun altro.


2. PRIMA LA SEMPLICITA'
-----------------------

Il minimo codice che risolve il problema, e nient'altro:

- nessuna funzione oltre a quella chiesta;
- nessuna astrazione per un solo chiamante;
- nessuna opzione aggiunta "per flessibilita'" che nessuno ha chiesto;
- nessuna gestione di errori impossibili.

Tre funzionalita' sono state escluse dall'utente e non si ripropongono:
auto-tuning del buffer SCP, verifica della host key (si resta su
AutoAddPolicy), autenticazione con chiavi SSH.

Se vengono 200 righe dove ne bastavano 50, si riscrive.


3. MODIFICHE CHIRURGICHE
------------------------

- Toccare solo quello che serve. Non "migliorare" il codice accanto, i
  commenti accanto, la formattazione accanto.
- Non rifattorizzare quello che non e' rotto.
- Seguire lo stile che c'e' - commenti e nomi in italiano, senza lettere
  accentate (`e'`, `perche'`) - anche dove si farebbe diversamente.
- Codice morto trovato per strada: segnalarlo, non cancellarlo di propria
  iniziativa.
- Cancellare invece quello che la modifica ha reso orfano: import,
  variabili, attributi che non legge piu' nessuno.

La prova: ogni riga cambiata deve risalire alla richiesta.


4. OBIETTIVI VERIFICABILI
-------------------------

Tradurre la richiesta in qualcosa che si possa controllare, e ripetere il
controllo fino a che passa:

- "aggiungi un controllo"  ->  prima il test che lo pretende, poi il codice;
- "correggi il bug"        ->  prima il test che lo riproduce, poi la
                               correzione;
- "pulisci X"              ->  test verdi prima, test verdi dopo.

Verde vuol dire tutti e cinque, e nessuno richiede un apparato di rete:

    py -3 FileTrasf-inator.py --selftest
    py -3 test-logica.py
    py -3 test-gui.py
    py -3 test-layout.py
    py -3 test-scp.py

I quattro test-*.py accettano come argomento il percorso del sorgente da
esaminare: si puo' rompere apposta una correzione su una copia e vedere se
la suite se ne accorge. Un test che resta verde su codice guasto non
protegge niente.

Il .bat di compilazione (Crea-build.bat) lo lancia l'utente, mai il modello.
