@echo off
rem NeuGI MotherShip uninstall for Windows. Double-click me, or
rem run from a terminal: uninstall.bat
rem Hands over to uninstall.ps1, which finds Python 3.10 or newer
rem and runs installer.py, which prints the exact removal
rem plan. Your data folder is kept unless --purge-data is
rem given. No administrator rights needed. See INSTALL.md.
setlocal
rem UTF-8 stdio/file IO in Python regardless of the
rem console code page (cp1252 crash class, audit B9).
set PYTHONUTF8=1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall.ps1" %*
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (
  echo.
  echo Uninstall did not finish. Read the message above,
  echo fix that one thing, then run uninstall.bat again.
  pause
  exit /b %RC%
)
rem Double-clicked from Explorer? Keep the window open so the
rem result can be read. From a terminal, do not pause.
echo "%cmdcmdline%" | find /I "%~nx0" >nul
if not errorlevel 1 pause
exit /b %RC%
