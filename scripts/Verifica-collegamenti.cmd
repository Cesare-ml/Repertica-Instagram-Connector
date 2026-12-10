@echo off
rem Prova reale e di sola lettura: Meta riconosce l'account e le immagini escono dal tuo dominio pubblico (R2).
rem Su R2 carica, rilegge e cancella una minuscola immagine di prova; su Instagram non pubblica nulla. Doppio clic.
chcp 65001 >nul
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" goto nopython
".venv\Scripts\python.exe" -X utf8 -m repertica_instagram doctor --online --hosting
goto end
:nopython
echo Manca la cartella .venv. Apri PowerShell in questa cartella ed esegui:
echo   py -3.12 -m venv .venv
echo   .venv\Scripts\python.exe -m pip install -e .
:end
echo.
pause
