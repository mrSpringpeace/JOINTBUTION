@echo off
setlocal EnableExtensions

REM Launch the desktop application from the repository-local virtual environment.
cd /d "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"
set "PYTHONW=%~dp0.venv\Scripts\pythonw.exe"

if not exist "%PYTHON%" (
  echo JOINTBUTION cannot start because .venv is missing.
  echo Create the virtual environment and install requirements first.
  pause
  exit /b 1
)

if not exist "%PYTHONW%" set "PYTHONW=%PYTHON%"

"%PYTHON%" -c "import PySide6; import jointbution.gui.app" >nul 2>&1
if errorlevel 1 (
  echo JOINTBUTION cannot start because the GUI dependencies are not installed.
  echo Install the locked requirements into .venv first.
  pause
  exit /b 1
)

if /i "%~1"=="--check" (
  echo JOINTBUTION GUI launcher is ready.
  exit /b 0
)

start "JOINTBUTION" "%PYTHONW%" -m jointbution.gui %*
if errorlevel 1 (
  echo JOINTBUTION could not be launched.
  pause
  exit /b 1
)

exit /b 0
