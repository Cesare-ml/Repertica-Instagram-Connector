@echo off
rem Collega Cloudflare R2 (le immagini dei caroselli): incolli le chiavi in campi nascosti, mai in chat. Doppio clic.
rem Il programma prova davvero il caricamento (carica, rilegge dall'indirizzo pubblico, cancella una minuscola immagine)
rem e salva le chiavi nel file .env solo se la prova riesce. Su Instagram non pubblica nulla.
chcp 65001 >nul
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" goto nopython
".venv\Scripts\python.exe" -X utf8 -m repertica_instagram connect-r2
goto end
:nopython
echo Manca la cartella .venv. Apri PowerShell in questa cartella ed esegui:
echo   py -3.12 -m venv .venv
echo   .venv\Scripts\python.exe -m pip install -e .
:end
echo.
pause
