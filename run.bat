@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3.12 -m venv .venv
if errorlevel 1 goto end
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto end
.venv\Scripts\python.exe research.py all
if errorlevel 1 goto end
start "" http://127.0.0.1:3000
.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 3000
:end
pause
