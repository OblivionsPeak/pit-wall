@echo off
cd /d "%~dp0.."
if not exist .venv-build py -3.12 -m venv .venv-build || exit /b 1
.venv-build\Scripts\python.exe -m pip install -q -r requirements.txt pyinstaller || exit /b 1
.venv-build\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name OpMoPitWall --icon helper\opmo.ico --collect-all irsdk pitwall_helper.py || exit /b 1
dist\OpMoPitWall.exe --selftest || exit /b 1
echo Built dist\OpMoPitWall.exe
