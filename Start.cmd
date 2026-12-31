@echo off
setlocal
cd /d "%~dp0" || exit /b 1

if not exist ".venv\Scripts\python.exe" (
    echo Python environment missing. Follow First installation in README.md.
    pause
    exit /b 1
)

echo AI Storyteller
echo.
echo Game       http://127.0.0.1:8000/
echo Playtest   http://127.0.0.1:8000/playtest
echo.
echo Wait for "Application startup complete" and keep this window open.
echo Press Ctrl+C to stop the server.
echo.
".venv\Scripts\python.exe" -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
if errorlevel 1 (
    echo Server stopped. Check the message above.
    pause
    exit /b 1
)
