# Setup Repertica Instagram Connector on Windows. Run from extracted project folder.
# User chooses whether to register MCP clients and local scheduling.
param(
  [switch]$SkipCodex,
  [switch]$SkipClaude,
  [switch]$EnableLocalScheduler
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root
Write-Host 'Repertica Instagram Connector - installazione locale'
if (!(Get-Command py -ErrorAction SilentlyContinue)) {
  throw 'Python non trovato. Installa Python 3.11+ da python.org e riprova.'
}
if (!(Test-Path '.venv\Scripts\python.exe')) {
  & py -3 -m venv .venv
  if ($LASTEXITCODE -ne 0) { throw 'Impossibile creare virtualenv' }
}
$python = (Resolve-Path '.venv\Scripts\python.exe').Path
& $python -m pip install -e .
if ($LASTEXITCODE -ne 0) { throw 'Installazione Python fallita' }
if (!(Test-Path '.env')) {
  Copy-Item '.env.example' '.env'
  Write-Host '.env creato: dovrai compilare le credenziali Instagram sulla tua macchina.'
}
if (!$SkipCodex -and (Get-Command codex -ErrorAction SilentlyContinue)) {
  & codex mcp add repertica-instagram -- $python -m repertica_instagram serve
  if ($LASTEXITCODE -eq 0) { Write-Host 'Connettore registrato in Codex.' }
}
if (!$SkipClaude -and (Get-Command claude -ErrorAction SilentlyContinue)) {
  & claude mcp add --scope user --transport stdio repertica-instagram -- $python -m repertica_instagram serve
  if ($LASTEXITCODE -eq 0) { Write-Host 'Connettore registrato in Claude Code.' }
}
if ($EnableLocalScheduler) {
  & (Join-Path $PSScriptRoot 'install-windows-task.ps1')
}
& $python -m repertica_instagram doctor
Write-Host 'Installazione conclusa. Usa demo per generare il primo carosello senza pubblicarlo.'
Write-Host ('  ' + $python + ' -m repertica_instagram demo')
Write-Host 'Per collegare Instagram, usa un terminale PowerShell personale (NON una chat IA):'
Write-Host ('  ' + $python + ' -m repertica_instagram connect')
