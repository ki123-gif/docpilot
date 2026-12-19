@echo off
setlocal
cd /d "%~dp0.."
".\backend\.venv\Scripts\python.exe" -B -X utf8 deploy\deepseek.py
pause
