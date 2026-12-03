@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
echo Arcaea b50 analyzer: http://127.0.0.1:8765
start "" http://127.0.0.1:8765
python app.py
pause
