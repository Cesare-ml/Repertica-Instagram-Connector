# Registra l'attivita' "Repertica Instagram Publisher": ogni pochi minuti esegue `run-due`, che pubblica i
# post programmati arrivati all'orario, rinnova da solo il token Meta e legge le statistiche dei post.
# Eseguire in PowerShell dalla cartella del progetto:  .\scripts\install-windows-task.ps1
# Anteprima senza creare nulla:                         .\scripts\install-windows-task.ps1 -DryRun
# Rimozione:                                            .\scripts\install-windows-task.ps1 -Remove
#
# Il PC deve essere acceso con la tua sessione di Windows aperta (anche bloccata). Non risveglia il PC dalla
# sospensione di proposito: un risveglio ogni 5 minuti lo terrebbe sveglio tutta la notte. Se all'orario di un
# post il PC dormiva, il post parte al risveglio, purche' entro la finestra di tolleranza
# (REPERTICA_LATE_GRACE_MINUTES, 120 di default); oltre, viene saltato e non pubblicato fuori tempo.
param(
  [ValidateRange(1, 60)][int]$EveryMinutes = 5,
  [switch]$DryRun,
  [switch]$Remove,
  [switch]$NoStart,
  [string]$Engine      # il motore incluso nell'app installata; senza, usa Python dalla cartella .venv
)
$ErrorActionPreference = 'Stop'
$name = 'Repertica Instagram Publisher'

if ($Remove) {
  if ($DryRun) { Write-Host "[DryRun] Rimuoverei l'attivita' '$name'"; return }
  Unregister-ScheduledTask -TaskName $name -Confirm:$false
  Write-Host "Attivita' '$name' rimossa."
  return
}

if ($Engine) {
  if (!(Test-Path -LiteralPath $Engine)) { throw "Motore non trovato: $Engine" }
  $python = (Resolve-Path -LiteralPath $Engine).Path
  $root = Split-Path -Parent $python
  $arguments = 'run-due'
} else {
  $root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
  # pythonw.exe non apre nessuna finestra nera ogni 5 minuti; l'esito va in <dati>\logs\run-due.log.
  $python = Join-Path $root '.venv\Scripts\pythonw.exe'
  $arguments = '-m repertica_instagram run-due'
  if (!(Test-Path $python)) {
    throw "Prima crea .venv: py -3 -m venv .venv  e poi  .venv\Scripts\python.exe -m pip install -e ."
  }
}
$console = if ($Engine) { $null } else { Join-Path $root '.venv\Scripts\python.exe' }

$action   = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $root
$trigger  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes)
# StartWhenAvailable: se il PC era spento o dormiva all'ora prevista, esegue appena torna disponibile (il
# connettore poi decide da solo se il post e' ancora in tempo oppure troppo in ritardo e va saltato).
# IgnoreNew: mai due esecuzioni in parallelo. Niente WakeToRun, vedi sopra.
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
  -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) `
  -LogonType Interactive -RunLevel Limited

if ($DryRun) {
  Write-Host "[DryRun] Registrerei '$name':"
  Write-Host "  programma : $python $arguments"
  Write-Host "  cartella  : $root"
  Write-Host "  frequenza : ogni $EveryMinutes minuti, e subito al ritorno da spegnimento/sospensione"
  Write-Host "  utente    : $($principal.UserId) (solo quando e' connesso, senza privilegi di amministratore)"
  return
}

Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Attivita' '$name' creata: controllo ogni $EveryMinutes minuti."

if (-not $NoStart) {
  # Prima esecuzione subito, cosi' vedi con i tuoi occhi che parte: il "battito" che run-due scrive compare in status.
  Start-ScheduledTask -TaskName $name
  Start-Sleep -Seconds 15
  $info = Get-ScheduledTaskInfo -TaskName $name
  Write-Host ("Ultima esecuzione: {0}  esito: {1} (0 = ok)" -f $info.LastRunTime, $info.LastTaskResult)
  if ($console) { & $console -X utf8 -m repertica_instagram status }
}

Write-Host ""
Write-Host "Le pubblicazioni partono solo con il PC acceso e la tua sessione Windows aperta. Un post in ritardo oltre la"
Write-Host "finestra di tolleranza (REPERTICA_LATE_GRACE_MINUTES, 120 di default) viene saltato, mai pubblicato fuori tempo."
Write-Host "Stato in qualsiasi momento: doppio clic su scripts\Stato.cmd"
Write-Host "Rimozione: .\scripts\install-windows-task.ps1 -Remove"
