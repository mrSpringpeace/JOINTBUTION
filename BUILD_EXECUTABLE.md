# Building a standalone executable (.exe)

The build uses **Nuitka** and gives one Windows `.exe` with the window
application. Version 2.42 was built this way with Nuitka 4.4.4 and Python 3.13;
the file has about 34 MB and the build took 13 minutes.

## 1. Install Nuitka

In the project's virtual environment, with the pinned dependencies:

```powershell
.\.venv\Scripts\python.exe -m pip install "nuitka[onefile]"
```

If no C compiler is installed, Nuitka downloads one on the first build.

## 2. Build

Run `build_exe_nuitka.bat`; it takes the version for the file name from the package.
Or run this command on one line and replace X.XX with the version:

```powershell
.\.venv\Scripts\python.exe -m nuitka --onefile --assume-yes-for-downloads --enable-plugin=pyside6 --windows-console-mode=disable --windows-icon-from-ico=src\jointbution\gui\assets\jointbution.ico --include-package-data=jointbution --nofollow-import-to=pytest,tkinter --include-data-files=LICENSE=LICENSE --include-data-files=THIRD_PARTY_LICENSES.txt=THIRD_PARTY_LICENSES.txt --output-dir=build --output-filename=JOINTBUTION_vX.XX.exe src\jointbution\gui\__main__.py
```

- `--onefile` – bundle everything into a single `.exe`,
- `--enable-plugin=pyside6` – include the Qt parts the app needs,
- `--include-package-data=jointbution` – include the English and Czech texts and
  the window icon,
- `--windows-icon-from-ico=…` – the icon of the `.exe` file,
- `--include-data-files=…` – include the license texts.

## 3. Check

Start `build\JOINTBUTION_vX.XX.exe` from another folder on a computer without Python.
Switch the language, open and calculate a project and export an HTML and a PDF
report.

## 4. Publish

Attach `LICENSE` and `THIRD_PARTY_LICENSES.txt` to the release next to the
`.exe`. The LGPL libraries (Qt, PySide6) require their license to go with the
program.

When a version in `requirements-lock.txt` changes, update its line and license
text in `THIRD_PARTY_LICENSES.txt`; the test suite compares the versions.
