@echo off
rem NeuGI MotherShip install for Windows. Double-click me, or
rem run from a terminal: install.bat
rem Hands over to install.ps1, which finds Python 3.10 or newer
rem and runs installer.py, which does the real work (staged
rem copy, SHA256SUMS package check, rollback checkpoint,
rem launcher, manifest, doctor). No administrator rights,
rem no network, Python standard library only. See INSTALL.md.
setlocal
rem UTF-8 stdio/file IO in Python regardless of the
rem console code page (cp1252 crash class, audit B9).
set PYTHONUTF8=1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (
  echo.
  echo Install did not finish. Read the message above,
  echo fix that one thing, then run install.bat again.
  pause
  exit /b %RC%
)
rem Double-clicked from Explorer? Keep the window open so the
rem result can be read. From a terminal, do not pause.
echo "%cmdcmdline%" | find /I "%~nx0" >nul
if not errorlevel 1 pause
exit /b %RC%
