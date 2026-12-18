@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Tek dosya PadMate.exe hazirlaniyor...
where py >nul 2>nul
if errorlevel 1 (
  echo Python bulunamadi. python.org adresinden kurun ve "Add python.exe to PATH" secin.
  pause
  exit /b 1
)
if not exist .venv-build py -3 -m venv .venv-build
call .venv-build\Scripts\activate.bat
pip install -r requirements.txt pyinstaller
pyinstaller --noconfirm --onefile --noconsole --name PadMate ^
  --add-data "controller.html;." --collect-all vgamepad tray.py
echo.
echo Bitti: dist\PadMate.exe
echo Bu exe'yi istedigin yere kopyala. Baska bir PC'de kullanacaksan once ViGEmBus surucusunu kur.
pause
