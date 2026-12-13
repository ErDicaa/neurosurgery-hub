@echo off
title Neurosurgery Hub - Local Server
cd /d "%~dp0"
echo Starting Neurosurgery Hub on http://127.0.0.1:8765 ...
start "" http://127.0.0.1:8765
uv run uvicorn app.main:app --host 127.0.0.1 --port 8765
pause
