@echo off
setlocal
title FileTrasf-inator v5.3.3 - by Console di Spilamberto
cd /d "%~dp0"

:: ---------------------------------------------------------------------------
:: Ricerca di un Python 3.10+ REALE.
:: Il semplice "python --version" non basta: su Windows 11 senza Python
:: installato risponde lo stub del Microsoft Store, che esiste nel PATH ma non
:: esegue nulla. Il controllo sulla versione lo smaschera (esce con errore).
:: ---------------------------------------------------------------------------
set "PY="

py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=py -3"

if not defined PY (
    python -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY=python"
)

if not defined PY (
    echo.
    echo [ERRORE] Python 3.10 o superiore non trovato.
    echo.
    echo Scaricalo da https://www.python.org/downloads/
    echo Durante l'installazione spunta "Add python.exe to PATH".
    echo.
    echo Nota: se aprendo un terminale e digitando "python" si apre il
    echo Microsoft Store, allora Python NON e' installato: e' solo un
    echo collegamento segnaposto di Windows.
    echo.
    pause
    exit /b 1
)

:: ---------------------------------------------------------------------------
:: Dipendenze. Si usa "python -m pip" e non "pip": pip puo' non essere nel
:: PATH anche quando python c'e'. Le versioni sono quelle con cui passano i
:: test: senza, ogni PC installerebbe l'ultima uscita in quel momento.
:: ---------------------------------------------------------------------------
echo Controllo dipendenze...
%PY% -c "import netmiko, scp, paramiko" >nul 2>&1
if errorlevel 1 (
    echo Installazione delle librerie necessarie ^(netmiko, scp, paramiko^)...
    %PY% -m pip install --disable-pip-version-check netmiko==4.7.0 scp==0.15.0 paramiko==4.0.0
    if errorlevel 1 (
        echo.
        echo [ERRORE] Installazione delle dipendenze fallita.
        echo Se sei dietro un proxy aziendale puo' servire:
        echo     %PY% -m pip install --proxy http://proxy:porta netmiko==4.7.0 scp==0.15.0 paramiko==4.0.0
        echo.
        pause
        exit /b 1
    )
)

:: ---------------------------------------------------------------------------
:: Avvio
:: ---------------------------------------------------------------------------
echo Avvio FileTrasf-inator...
%PY% "%~dp0FileTrasf-inator.py"

if errorlevel 1 (
    echo.
    echo [ERRORE] Il programma e' terminato con un errore.
    pause
)

endlocal
