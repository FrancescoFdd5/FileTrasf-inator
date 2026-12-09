@echo off
setlocal
cd /d "%~dp0"

:: ---------------------------------------------------------------------------
:: Compila l'eseguibile della versione indicata in version.txt e lo deposita
:: in build\<nome>-v<versione>.exe - nient'altro finisce in build.
::
:: Struttura del progetto:
::     .\                    sorgenti della versione CORRENTE
::     .\version.txt         numero di versione
::     .\build\              solo eseguibili, uno per versione
::     .\archivio_versioni\  sorgenti delle versioni PRECEDENTI
:: ---------------------------------------------------------------------------

title FileTrasf-inator - creazione build

:: --- Deve girare dalla cartella principale, non da una copia archiviata -----
:: Una copia dentro build\ o archivio_versioni\ ha accanto a se' tutti i file
:: del progetto: senza questo controllo compilerebbe annidandosi in se stessa.
for %%A in ("%~dp0..") do set "PADRE=%%~nxA"
if /i "%PADRE%"=="build"             goto :copia_archiviata
if /i "%PADRE%"=="archivio_versioni" goto :copia_archiviata

if not exist "version.txt" (
    echo [ERRORE] version.txt non trovato in questa cartella.
    echo          Lo script va lanciato dalla cartella principale del progetto.
    pause
    exit /b 1
)
if not exist "FileTrasf-inator.py" (
    echo [ERRORE] FileTrasf-inator.py non trovato in questa cartella.
    pause
    exit /b 1
)
:: Questi tre finiscono DENTRO l'eseguibile: le guide sono quello che il pulsante
:: "Info" mostra a video (GUIDE.txt in inglese), l'icona vale sia per l'exe sia
:: per le finestre. Senza la guida il pulsante Info resterebbe vuoto; senza
:: l'icona PyInstaller si fermerebbe con un errore poco chiaro.
if not exist "GUIDA.txt" (
    echo [ERRORE] GUIDA.txt non trovato in questa cartella.
    echo          Serve: viene incluso nell'exe e mostrato dal pulsante Info.
    pause
    exit /b 1
)
if not exist "GUIDE.txt" (
    echo [ERRORE] GUIDE.txt non trovato in questa cartella.
    echo          Serve: e' la guida inglese, inclusa nell'exe e mostrata da Info.
    pause
    exit /b 1
)
if not exist "scp.ico" (
    echo [ERRORE] scp.ico non trovato in questa cartella.
    echo          Serve: e' l'icona dell'eseguibile e delle finestre.
    pause
    exit /b 1
)

:: --- Interprete Python ------------------------------------------------------
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if not defined PY (
    python -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    echo [ERRORE] Python 3.10+ non trovato.
    pause
    exit /b 1
)

:: --- Versione dichiarata in version.txt -------------------------------------
set "VER="
set /p VER=<version.txt
if not defined VER (
    echo [ERRORE] version.txt e' vuoto.
    pause
    exit /b 1
)
echo %VER%|findstr /r /c:"^[0-9][0-9.]*$" >nul
if errorlevel 1 (
    echo [ERRORE] version.txt contiene "%VER%", che non e' un numero di versione.
    echo          Deve contenere solo il numero, per esempio: 1.2.3
    pause
    exit /b 1
)

:: --- Versione dichiarata nel sorgente ---------------------------------------
:: Si usa findstr e non python: dentro a for /f ('...') gli apici singoli del
:: codice Python chiuderebbero in anticipo la stringa del comando. I delimitatori
:: sono le virgolette, quindi il token 2 di   __version__ = "1.2.3"   e' il numero.
set "VERPY="
for /f tokens^=2^ delims^=^" %%V in ('findstr /b /c:"__version__ = " FileTrasf-inator.py') do set "VERPY=%%V"
if not defined VERPY (
    echo [ERRORE] Impossibile leggere __version__ da FileTrasf-inator.py
    pause
    exit /b 1
)

:: --- Le due devono coincidere: l'exe porta il numero, la finestra pure -------
if not "%VER%"=="%VERPY%" (
    echo ============================================================
    echo  [ERRORE] Versioni non allineate
    echo ============================================================
    echo    version.txt .......... %VER%
    echo    __version__ nel .py .. %VERPY%
    echo.
    echo  Allinea i due valori e rilancia: l'eseguibile prende il numero
    echo  da version.txt, mentre titolo e log della finestra usano quello
    echo  del sorgente.
    pause
    exit /b 1
)
echo Versione: %VER%

:: --- I test devono passare prima di produrre un eseguibile -------------------
echo.
echo Eseguo i test...
%PY% FileTrasf-inator.py --selftest || goto :test_ko
%PY% test-logica.py                  || goto :test_ko
%PY% test-gui.py                     || goto :test_ko
%PY% test-layout.py                  || goto :test_ko
%PY% test-scp.py                     || goto :test_ko
echo Test superati.

echo.
echo Controllo PyInstaller...
%PY% -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo Installazione di PyInstaller...
    %PY% -m pip install --disable-pip-version-check pyinstaller==6.22.0
    if errorlevel 1 (
        echo [ERRORE] Installazione di PyInstaller fallita.
        pause
        exit /b 1
    )
)

:: Le librerie finiscono dentro l'exe: le loro versioni si scrivono qui, cosi'
:: a build fatta si sa con cosa e' stato compilato. Due build dello stesso
:: numero fatte su PC diversi potrebbero altrimenti differire senza saperlo.
%PY% -c "import netmiko, scp, paramiko, PyInstaller; print('Librerie: netmiko', netmiko.__version__, '- scp', scp.__version__, '- paramiko', paramiko.__version__, '- PyInstaller', PyInstaller.__version__)"

set "NOME=FileTrasf-inator-v%VER%"
:: I file di lavoro di PyInstaller vanno nel temporaneo: build\ resta pulita.
set "LAVORO=%TEMP%\build-FileTrasf-inator"

if not exist "build" mkdir "build"
if exist "%LAVORO%" rmdir /s /q "%LAVORO%"

echo.
echo Compilazione di %NOME%.exe ...
:: --add-data e --icon vogliono il percorso ASSOLUTO del sorgente: PyInstaller
:: risolve i percorsi relativi rispetto alla cartella dello .spec, che qui e'
:: in %TEMP%. Con "GUIDA.txt" cercherebbe li' dentro e la build fallirebbe.
:: L'icona serve due volte: --icon la mette sull'exe in Esplora risorse,
:: --add-data la fa arrivare al programma, che la usa per le finestre.
::
:: Le --exclude-module tolgono librerie che PyInstaller imbarcherebbe senza
:: che il programma le usi mai: circa 4 MB su 20.
::   invoke, unittest, asyncio   paramiko importa invoke solo se c'e', per gli
::                               ssh_config con "Match exec", e invoke si tira
::                               dietro unittest e asyncio
::   ssl, _ssl, _hashlib         sono loro a portare libcrypto e libssl. La
::                               crittografia di paramiko sta in cryptography,
::                               che OpenSSL lo ha dentro, e md5 e sha512 Python
::                               li calcola anche senza
::   bz2, lzma, zstd             compressione per zipfile e shutil, mai usata
::   multiprocessing, decimal, xml   mai caricati
:: Se un aggiornamento di netmiko o paramiko cominciasse a usarne una, l'exe
:: si fermerebbe all'avvio con ModuleNotFoundError: va tolta da qui.
%PY% -m PyInstaller ^
    --onefile ^
    --windowed ^
    --noconfirm ^
    --clean ^
    --name "%NOME%" ^
    --distpath "build" ^
    --workpath "%LAVORO%" ^
    --specpath "%LAVORO%" ^
    --icon "%~dp0scp.ico" ^
    --add-data "%~dp0GUIDA.txt;." ^
    --add-data "%~dp0GUIDE.txt;." ^
    --add-data "%~dp0scp.ico;." ^
    --hidden-import netmiko ^
    --hidden-import scp ^
    --hidden-import paramiko ^
    --exclude-module invoke --exclude-module unittest --exclude-module asyncio ^
    --exclude-module ssl --exclude-module _ssl --exclude-module _hashlib ^
    --exclude-module bz2 --exclude-module _bz2 --exclude-module lzma --exclude-module _lzma ^
    --exclude-module compression.zstd --exclude-module _zstd ^
    --exclude-module multiprocessing ^
    --exclude-module decimal --exclude-module _decimal --exclude-module _pydecimal ^
    --exclude-module xml --exclude-module pyexpat --exclude-module xmlrpc ^
    FileTrasf-inator.py

if errorlevel 1 (
    echo.
    echo [ERRORE] Compilazione fallita.
    call :pulisci
    pause
    exit /b 1
)

call :pulisci

if not exist "build\%NOME%.exe" (
    echo.
    echo [ERRORE] PyInstaller non ha segnalato errori ma build\%NOME%.exe non c'e'.
    pause
    exit /b 1
)

set "DIM=?"
for %%F in ("build\%NOME%.exe") do set "DIM=%%~zF"

echo.
echo ============================================================
echo  BUILD COMPLETATA
echo  Eseguibile:  build\%NOME%.exe
echo  Dimensione:  %DIM% byte
echo  Non richiede Python sulla macchina di destinazione.
echo ============================================================
pause
endlocal
exit /b 0

:pulisci
rmdir /s /q "%LAVORO%" 2>nul
exit /b 0

:copia_archiviata
echo ============================================================
echo  [ERRORE] Questa e' una copia archiviata degli script di build
echo ============================================================
echo  Cartella:  %~dp0
echo.
echo  Compilando da qui creeresti una cartella build annidata dentro
echo  l'archivio. Lancia lo script dalla cartella principale del progetto.
pause
exit /b 1

:test_ko
echo.
echo [ERRORE] I test non sono stati superati: build annullata.
pause
exit /b 1
