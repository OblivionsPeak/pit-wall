@echo off
cd /d "%~dp0.."
py -3.12 -m PyInstaller --noconfirm --clean --onefile --windowed --name OpMoPitWall --icon helper\opmo.ico --collect-all irsdk pitwall_helper.py || exit /b 1
dist\OpMoPitWall.exe --selftest || exit /b 1
echo Built dist\OpMoPitWall.exe
