@echo off
setlocal
cd /d "%~dp0"
if not defined LIPREADER_HOME (
  if exist D:\ (
    set "LIPREADER_HOME=D:\CodexData\LipReader"
  ) else (
    set "LIPREADER_HOME=%~dp0runtime"
  )
)
set "PY=%LIPREADER_HOME%\runtime\Scripts\pythonw.exe"
if not exist "%PY%" (
  echo Please run the setup script first.
  pause
  exit /b 1
)
start "" "%PY%" -E -s -B -X utf8 "%~dp0app.py"
