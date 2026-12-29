@echo off
setlocal EnableExtensions

REM Builds one window executable. See BUILD_EXECUTABLE.md. The EXE is not started.

cd /d "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
  echo Create the local .venv and install the package before building.
  exit /b 1
)

"%PYTHON%" -m nuitka --onefile --assume-yes-for-downloads --enable-plugin=pyside6 --windows-console-mode=disable --windows-icon-from-ico=src\jointbution\gui\assets\jointbution.ico --include-package-data=jointbution --nofollow-import-to=pytest,tkinter --include-data-files=LICENSE=LICENSE --include-data-files=THIRD_PARTY_LICENSES.txt=THIRD_PARTY_LICENSES.txt --output-dir=build --output-filename=JOINTBUTION.exe src\jointbution\gui\__main__.py
if errorlevel 1 (
  echo Nuitka failed.
  exit /b 1
)

echo The build is finished: build\JOINTBUTION.exe
exit /b 0
