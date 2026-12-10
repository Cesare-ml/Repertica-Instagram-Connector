@echo off
rem Una schermata: e' tutto a posto, cosa aspetta, cosa parte per prima. Doppio clic.
chcp 65001 >nul
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" goto nopython
".venv\Scripts\python.exe" -X utf8 -m repertica_instagram status
goto end
:nopython
echo Manca la cartella .venv. Apri PowerShell in questa cartella ed esegui:
echo   py -3.12 -m venv .venv
echo   .venv\Scripts\python.exe -m pip install -e .
:end
echo.
pause
