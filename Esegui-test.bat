@echo off
setlocal
title FileTrasf-inator - test
cd /d "%~dp0"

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

set "ESITO=0"

echo ============================================================
echo  1/5  Selftest delle funzioni interne
echo ============================================================
%PY% FileTrasf-inator.py --selftest
if errorlevel 1 set "ESITO=1"

echo.
echo ============================================================
echo  2/5  Logica CLI e trasferimento ^(sessione simulata^)
echo ============================================================
%PY% test-logica.py
if errorlevel 1 set "ESITO=1"

echo.
echo ============================================================
echo  3/5  Costruzione dell'interfaccia grafica
echo ============================================================
%PY% test-gui.py
if errorlevel 1 set "ESITO=1"

echo.
echo ============================================================
echo  4/5  Ridimensionamento della finestra
echo ============================================================
%PY% test-layout.py
if errorlevel 1 set "ESITO=1"

echo.
echo ============================================================
echo  5/5  Trasferimento SCP reale su server di prova locale
echo ============================================================
%PY% test-scp.py
if errorlevel 1 set "ESITO=1"

echo.
if "%ESITO%"=="0" (
    echo ============================================================
    echo  TUTTI I TEST SUPERATI
    echo ============================================================
) else (
    echo ============================================================
    echo  ALCUNI TEST SONO FALLITI - vedi il dettaglio sopra
    echo ============================================================
)
pause
:: %ESITO% va espanso PRIMA che endlocal lo cancelli: da qui la riga unica
endlocal & exit /b %ESITO%
