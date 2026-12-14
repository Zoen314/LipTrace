@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "OPTION="
if /i "%~1"=="--local" set "OPTION=--local"
if /i "%~2"=="--local" set "OPTION=--local"
py -3.12 -V >nul 2>&1
if errorlevel 1 (
  python -E -s -B -X utf8 tools\setup.py %OPTION%
) else (
  py -3.12 -E -s -B -X utf8 tools\setup.py %OPTION%
)
set "DONE=%errorlevel%"
if not "%DONE%"=="0" echo Please check the messages above. Windows x64 and Python 3.12 are required.
if /i not "%~1"=="--no-pause" if /i not "%~2"=="--no-pause" pause
exit /b %DONE%
