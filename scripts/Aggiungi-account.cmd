@echo off
rem Collega un altro tuo account Instagram. Doppio clic. Il token (se serve) lo incolli in un campo nascosto.
chcp 65001 >nul
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" goto nopython
".venv\Scripts\python.exe" -X utf8 -m repertica_instagram add-account
goto end
:nopython
echo Manca la cartella .venv. Apri PowerShell in questa cartella ed esegui:
echo   py -3.12 -m venv .venv
echo   .venv\Scripts\python.exe -m pip install -e .
:end
echo.
pause
