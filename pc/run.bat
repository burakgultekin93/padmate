@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python bulunamadi. python.org adresinden kurun ve "Add python.exe to PATH" secin.
  pause
  exit /b 1
)
if not exist .venv (
  echo Ilk kurulum yapiliyor, biraz surebilir...
  py -3 -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
start "" http://localhost:8080/host
python server.py
pause
