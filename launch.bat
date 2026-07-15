@echo off
title Relay
cd /d "%~dp0"

python --version >nul 2>&1
if errorlevel 1 (
    echo Python isn't installed or isn't on PATH. Grab it from python.org and check "Add to PATH" during install.
    pause
    exit /b 1
)

pip install -r requirements.txt -q

if not exist config.json (
    echo No config.json found, run this once so it gets generated, then fill it in.
)

python bot.py
pause
