@echo off
setlocal EnableExtensions

REM Builds one window executable. See BUILD_EXECUTABLE.md. The EXE is not started.

cd /d "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
  echo Create the local .venv and install the package before building.
  exit /b 1
)

REM The file name carries the version, for example JOINTBUTION_v2.42.exe.
set "VERSION="
for /f "delims=" %%V in ('call "%PYTHON%" -c "import jointbution; print(jointbution.__version__)"') do set "VERSION=%%V"
if not defined VERSION (
  echo The version was not found. Install the package into .venv first.
  exit /b 1
)

"%PYTHON%" -m nuitka --onefile --assume-yes-for-downloads --enable-plugin=pyside6 --windows-console-mode=disable --windows-icon-from-ico=src\jointbution\gui\assets\jointbution.ico --include-package-data=jointbution --nofollow-import-to=pytest,tkinter --include-data-files=LICENSE=LICENSE --include-data-files=THIRD_PARTY_LICENSES.txt=THIRD_PARTY_LICENSES.txt --output-dir=build --output-filename=JOINTBUTION_v%VERSION%.exe src\jointbution\gui\__main__.py
if errorlevel 1 (
  echo Nuitka failed.
  exit /b 1
)

echo The build is finished: build\JOINTBUTION_v%VERSION%.exe
exit /b 0
