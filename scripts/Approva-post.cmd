@echo off
rem Rivedi e approva i post uno a uno: per ognuno vedi anteprima e caption e digiti "APPROVO <codice>".
rem Ogni post approvato va subito in coda e parte da solo all'orario previsto. Doppio clic.
chcp 65001 >nul
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" goto nopython
set "FINO="
set /p FINO=Approva i post fino a quale data? Scrivi AAAA-MM-GG, oppure premi INVIO per tutti:
if "%FINO%"=="" (
  ".venv\Scripts\python.exe" -X utf8 -m repertica_instagram review
) else (
  ".venv\Scripts\python.exe" -X utf8 -m repertica_instagram review --until %FINO%
)
goto end
:nopython
echo Manca la cartella .venv. Apri PowerShell in questa cartella ed esegui:
echo   py -3.12 -m venv .venv
echo   .venv\Scripts\python.exe -m pip install -e .
:end
echo.
pause
