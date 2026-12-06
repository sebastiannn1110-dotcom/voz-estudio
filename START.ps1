$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) { throw 'Ejecute primero INSTALL.ps1.' }
& '.\.venv\Scripts\python.exe' 'run.py'
