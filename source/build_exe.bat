@echo off
cd /d "%~dp0"
echo Building CaseWatch.exe ...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "CaseWatch" ^
  --icon "ui\icon.ico" ^
  --add-data "ui;ui" ^
  --distpath ".." ^
  casewatch.py
echo.
echo Done. Output: ..\CaseWatch.exe
pause
