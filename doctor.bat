@echo off
rem NeuGI MotherShip doctor for Windows. Double-click me, or
rem run from a terminal: doctor.bat
rem Hands over to doctor.ps1, which finds Python 3.10 or newer
rem and runs installer.py. No administrator rights needed.
setlocal
rem UTF-8 stdio/file IO in Python regardless of the
rem console code page (cp1252 crash class, audit B9).
set PYTHONUTF8=1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0doctor.ps1" %*
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (
  echo.
  echo Doctor did not finish. Read the message above,
  echo fix that one thing, then run doctor.bat again.
  pause
  exit /b %RC%
)
rem Double-clicked from Explorer? Keep the window open so the
rem result can be read. From a terminal, do not pause.
echo "%cmdcmdline%" | find /I "%~nx0" >nul
if not errorlevel 1 pause
exit /b %RC%
