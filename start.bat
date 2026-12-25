@echo off
title CareGuide Document Intelligence Launcher
echo ============================================================
echo   Starting CareGuide AI Document Intelligence System
echo   Backend API : http://localhost:8000  (Swagger: /docs)
echo   Frontend UI : http://localhost:3000
echo ============================================================

start "CareGuide Backend API" cmd /k "cd /d "%~dp0backend" && .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
timeout /t 3 /nobreak >nul
start "CareGuide Frontend UI" cmd /k "cd /d "%~dp0frontend" && npm run dev"

echo Both servers launched! Open http://localhost:3000 in your browser.
