$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) { python -m venv .venv }
& '.\.venv\Scripts\python.exe' -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Falló la instalación Python.' }
& '.\.venv\Scripts\python.exe' -m pip install --target '.engines\praat-local' --no-deps --only-binary=:all: --require-hashes -r docs/requirements-praat.txt
if ($LASTEXITCODE -ne 0) { throw 'Falló la instalación local de Praat para Windows x64 y Python 3.12.' }
& '.\.venv\Scripts\python.exe' scripts/download_model.py
if ($LASTEXITCODE -ne 0) { throw 'Falló la descarga de la voz.' }
Push-Location frontend
try { npm.cmd ci; if ($LASTEXITCODE -ne 0) { throw 'Falló npm ci.' }; npm.cmd run build; if ($LASTEXITCODE -ne 0) { throw 'Falló la compilación.' } } finally { Pop-Location }
Write-Output 'Instalación preparada. Ejecute INICIAR.cmd.'
