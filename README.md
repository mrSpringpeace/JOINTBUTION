<h1>
  <img src="assets/icon.png" alt="" width="44" valign="middle">
  JOINTBUTION
</h1>

**Desktop application for load distribution in fastener groups and strength
checks of riveted, bolted and stud joints** in aluminium alloy and steel
structures. It gives the force in every fastener and a reserve factor for every
check, and names the governing load case.

Python 3.13 · PySide6 · NumPy · Pint.

Current version: **2.42**, in development. The project file format may still
change; older files are migrated when opened.

[![Discord](https://img.shields.io/badge/Discord-join%20the%20chat-5865F2?logo=discord&logoColor=white)](https://discord.gg/qHYEwrkfWm)

> ⚠️ This repository is **read-only**. Issues are welcome, but external pull
> requests are not accepted at this time.
>
> 💬 Questions, feedback or ideas? Join the
> [Discord server](https://discord.gg/qHYEwrkfWm), shared with BEAMER.

![JOINTBUTION 2.42 – riveted lap joint under an eccentric load: loads, forces in the rivets and the joint checks](assets/screenshot.png)

> ### ⚠️ Disclaimer
>
> JOINTBUTION is an **engineering aid**, not a certified design tool. It is
> provided **as is**, without any warranty (see [LICENSE](LICENSE)). Results may
> contain errors and are not a proof of strength. **Always verify any result with
> an independent method** before using it in design, analysis or certification.
> The authors accept no responsibility for decisions made on the basis of its
> output.

---

## Features

- **Load distribution** — planar fastener group under in-plane forces and
  moments: a rigid group with relative weights, or connectors with a stated
  stiffness in N/mm, which also gives displacements.
- **Load cases, combinations & envelope** — combinations with free factors, and
  an envelope that names the lowest **reserve factor (RF)** and the governing
  case of every check.
- **Fastener checks** — shear, tension and shear-tension interaction
  (NASA-STD-5020B).
- **Member checks** — bearing (MIL-HDBK-5J, ECSS-E-HB-32-23A), edge shear-out
  and net-section tension (ECSS-E-HB-32-23A).
- **Preloaded bolts** — separation, slip, bolt yield, crushing under the head and
  stress at tightening. The preload is given by force and scatter, or by torque
  and friction. This is not a proof to EN 17976 or VDI 2230.
- **Material library** — sheet, strip, plate and tubing values transcribed from
  MIL-HDBK-5J, and import of your own library.
- **No silent defaults** — a missing input leaves the check incomplete, and the
  joint cannot be reported as passed.
- **Reports** — HTML, PDF and CSV, and a JSON report from the command line.
- **Examples** — eleven projects in *File → Examples*: worked examples of ECSS and
  NASA documents, textbook cases and made-up joints. Each one states its source
  and the expected result.
- **Project files** — saved as `.joint`, a readable JSON text. Files named
  `.nytx` by earlier versions still open.
- **Import of older `.nyt` files** for load distribution. The strength values in
  them are kept, but not used as allowables.
- **Units** — SI and imperial.
- **Bilingual UI** — English / Czech, with light, grey and dark themes.

Loads are entered as ultimate loads. Bolt bending and fatigue are not assessed.

---

## Download

The [latest release](../../releases/latest)
has a single-file Windows `.exe`. No Python or installation is needed. The file is
not code-signed, so Windows SmartScreen may show a warning; click
**More info → Run anyway**.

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
.\.venv\Scripts\python.exe -m jointbution validate src\jointbution\examples\double_shear_bolts.joint
.\.venv\Scripts\python.exe -m jointbution solve PROJECT.joint
.\.venv\Scripts\python.exe -m jointbution assess PROJECT.joint
.\.venv\Scripts\python.exe -m jointbution --language cs report PROJECT.joint --output REPORT.html
.\.venv\Scripts\python.exe -m jointbution import-library SOURCE.joint LIBRARY.json --output TARGET.joint --snapshot-id SNAPSHOT
.\.venv\Scripts\python.exe -m jointbution import-nyt SOURCE.nyt --output TARGET.joint --project-id ID
```

`assess` prints a JSON report. The exit code is 0 whenever a report is produced;
the verdict is inside the report.

## Documentation

| Manual | What it is for |
|---|---|
| [Quick Guide](manuals/JOINTBUTION_1_Quick_Guide.pdf) | one joint from opening to the report, in a quarter of an hour |
| [User Guide](manuals/JOINTBUTION_2_User_Guide.pdf) | every page, window and field, results, reports, files and the command line |
| [Worked Examples](manuals/JOINTBUTION_3_Worked_Examples.pdf) | the eleven shipped projects, with hand calculations |
| [Theory Manual](manuals/JOINTBUTION_4_Theory_Manual.pdf) | equations, sources, limits of the methods and verification |

The numbers and field names in the manuals come from the program itself; see
[tools/build_manuals.py](tools/build_manuals.py). The content of the material
library is described, in Czech, in [libraries/README.md](libraries/README.md).

---

## How it works (short)

The joined parts are taken as rigid in the plane of the joint. The load is moved
to the center of the fastener group; each fastener then carries a share of the
force and of the moment according to its weight or stiffness, and the two parts
are added as vectors. The checks compare these forces with the allowable values
of the fastener and of each sheet: RF is the number that multiplies the load up
to the limit, so RF ≥ 1 means the check passes.

## Tests

The tests compare the results with worked examples from the public handbooks,
hand calculations, and general properties such as equilibrium, rotation of the
joint and a change of units. The main cases are listed in
the [Theory Manual](manuals/JOINTBUTION_4_Theory_Manual.pdf).

```powershell
.\.venv\Scripts\python.exe -m pytest -q --basetemp .pytest_tmp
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
