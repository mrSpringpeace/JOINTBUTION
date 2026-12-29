# JOINTBUTION

**Desktop application for load distribution in fastener groups and strength
checks of riveted, bolted and stud joints** in aluminium alloy and steel
structures.

Python 3.13 · PySide6 · NumPy · Pint. The window and reports are in English and
Czech; the technical documentation is in Czech.

Version **2.42**, in development. The project file format may still change; older
files are migrated when opened.

> ### Disclaimer
>
> JOINTBUTION is an **engineering aid**, not a certified design tool. It is
> provided **as is**, without any warranty (see [LICENSE](LICENSE)). Results may
> contain errors and are not a proof of strength. **Always verify any result with
> an independent method** before using it in design, analysis or certification.

## What it does

- **Load distribution** in a planar fastener group: a rigid group with relative
  weights, or connectors with a stated stiffness in N/mm.
- **Load cases and combinations** with free factors, and an envelope that names
  the lowest reserve factor and the governing case of every check.
- **Joint checks**:
  - fastener shear, tension and shear-tension interaction (NASA-STD-5020B),
  - member bearing (MIL-HDBK-5J, ECSS-E-HB-32-23A),
  - edge shear-out and net-section tension (ECSS-E-HB-32-23A).
- **Preloaded bolts**: separation, slip, bolt yield, crushing under the head and
  stress at tightening. The preload is given by force and scatter, or by torque
  and friction. This is not a proof to EN 17976 or VDI 2230.
- **Material library** transcribed from MIL-HDBK-5J, and import of your own.
- **Import of older `.nyt` files** for load distribution. The strength values in
  them are kept, but not used as allowables.
- **Reports** in HTML, PDF and CSV, and a JSON report from the command line.
- SI and imperial units.

A missing input is never replaced by a default: the check stays incomplete and
cannot be reported as passed. Loads are ultimate loads. Bolt bending and fatigue
are not assessed.

## Installation (from source)

Requires **Python 3.13** on Windows. From the project folder:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
```

Then start `JOINTBUTION_GUI.bat`. To build an `.exe`, see
[BUILD_EXECUTABLE.md](BUILD_EXECUTABLE.md).

## Command line

```powershell
.\.venv\Scripts\python.exe -m jointbution validate tests\fixtures\synthetic\minimal_valid.nytx
.\.venv\Scripts\python.exe -m jointbution solve PROJECT.nytx
.\.venv\Scripts\python.exe -m jointbution assess PROJECT.nytx
.\.venv\Scripts\python.exe -m jointbution --language cs report PROJECT.nytx --output REPORT.html
.\.venv\Scripts\python.exe -m jointbution import-library SOURCE.nytx LIBRARY.json --output TARGET.nytx --snapshot-id SNAPSHOT
.\.venv\Scripts\python.exe -m jointbution import-nyt SOURCE.nyt --output TARGET.nytx --project-id ID
```

`assess` prints a JSON report. The exit code is 0 whenever a report is produced;
the verdict is inside the report.

## Documentation (in Czech)

- [physics and methods](docs/FYZIKA_A_METODY.md)
- [architecture and data](docs/ARCHITEKTURA_A_DATA.md)
- [validation](docs/VALIDACE_A_PLAN.md)
- [sources](docs/ZDROJE.md) and the [source matrix](docs/ASSESSMENT_SOURCE_MATRIX.md)
- [material library](libraries/README.md)
- [rules for the code](AGENTS.md)

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q --basetemp .pytest_tmp\full
.\.venv\Scripts\python.exe -m ruff check src tests tools
.\.venv\Scripts\python.exe -m mypy --strict src tools
```

`tools/scrub_repository.py` looks for private names, paths and addresses before a
commit. It needs a private list of names stored outside the repository
(`JOINTBUTION_SCRUB_DENYLIST`) and refuses to run without it.

## License

Licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).
Copyright © 2026 The JOINTBUTION Authors.

The program uses third-party libraries under their own licenses, among them Qt
and PySide6 (GNU LGPL 3). The list, the license texts and links to the source
code are in [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).
