@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" abrir_estudio.py --escucha
if errorlevel 1 pause
