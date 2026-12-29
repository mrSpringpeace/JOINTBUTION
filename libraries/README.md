# Knihovny dovolených hodnot

`libraries/mil_hdbk_5j_rt.json` je veřejná knihovna
`jointbution.allowable_library` schema 2.

- `library_id`: `mil-hdbk-5j-rt`
- `library_revision`: `MIL-HDBK-5J 2003-01-31; transcription 1`

## Co soubor je

Přepis pokojových návrhových hodnot z MIL-HDBK-5J, *Metallic Materials and
Elements for Aerospace Vehicle Structures*, 31 January 2003. Distribution
statement A: approved for public release; distribution is unlimited. Příručka
je zrušená a nahrazená MMPDS. Veřejný rozcestník je
[MIL-HDBK-5J](https://everyspec.com/MIL-HDBK/MIL-HDBK-0001-0099/MIL_HDBK_5J_139/).

Pokryté tabulky:

| Tabulka | Produkt ve zdroji | Uložené řetězce |
|---|---|---|
| Table 3.2.3.0(b1), PDF 373 (tištěná 3-71) | 2024-T3 bare sheet, A a B | `2024`, `sheet`, `T3` |
| Table 3.7.6.0(b1), PDF 673 (tištěná 3-371) | 7075-T6/T62 bare sheet, A a B | `7075`, `sheet`, `T6` |
| Table 2.3.1.0(c1), PDF 71 (tištěná 2-17) | AISI 4130, S, ≤ 0.188 in | `AISI 4130`, formy níže, `normalized and tempered` |

Vstup přepisu je `libraries/sources/mil_hdbk_5j_rt.csv`. JSON se znovu sestaví
nástrojem `tools/build_mil_hdbk_5j_library.py --write`. `--check` skončí
nenulově, když se soubor liší od nového sestavení. Ruční úprava JSON by hash
knihovny rozbila.

## Pokojová teplota

Tabulky MIL-HDBK-5J jsou hodnoty při pokojové teplotě. Křivka teploty se
nepoužívá. Každý claim platí jen v okně 288.15 K–303.15 K. Mimo toto okno
matcher claim nepřijme. Chybějící návrhová teplota projektu není pokojová
teplota.

## Otlačení

§1.4.7.1: `Fbry` a `Fbru` jsou uvedeny pro e/D = 1.5 a 2.0. Hodnota pro
e/D = 1.5 není určena pro návrh s e/D < 1.5. Platí pro t/D 0.25–0.50. Jde o
hodnoty dry pin. Claim otlačení tuto mez nese v `limitations`. `e/D` je na
claimu; matcher ho neporovnává, pozdější metoda ho použije.

## Řetězce, které musí člen projektu použít

Shoda je přesná. Malá a velká písmena se neliší od jiného textu, mezera není
oddělovač a spojovník v označení slitiny se nedoplňuje.

Rodina materiálu je `aluminium_alloy` nebo `steel`.

Směr je `L` nebo `LT`. `L` nevyhoví claimu `LT`.

2024-T3 plech:

- `material_designation` = `2024`
- `product_form` = `sheet`
- `condition` = `T3`
- tloušťka 0.010–0.128 in nebo 0.129–0.249 in
- statistický základ `a_basis` a `b_basis`

Označení `2024-T3` jako jeden řetězec nevyhoví. Temper je samostatné `T3`.

7075 plech:

- `material_designation` = `7075`
- `product_form` = `sheet`
- `condition` = `T6`
- tloušťka 0.012–0.039 in, 0.040–0.125 in nebo 0.126–0.249 in
- statistický základ `a_basis` a `b_basis`

Tištěný sloupec tabulky je nadepsán T6 and T62. Uložený temper je přesně
`T6`. Člen s `condition` `T62` těmto claimům nevyhoví.

AISI 4130, plech, pás, deska a trubka:

- `material_designation` = `AISI 4130`
- `product_form` je jedno z `sheet`, `strip`, `plate`, `tubing`
- `condition` = `normalized and tempered`
- tloušťka 0.000–0.188 in; dolní mez 0.000 in je přepis sloupce ≤ 0.188 in
- statistický základ `s_basis`
- směr `L` a `LT`; zdroj u těchto řádků směr zrna neuvádí a hodnota je
  zapsána pro oba

Tištěný stav je Normalized and tempered, stress relieved. Uložený řetězec
`normalized and tempered` slova stress relieved neobsahuje. Člen je musí mít
přesně tak, jak jsou uložena.

V režimu `single_value` jsou A a B pro stejné kvalifikátory nejednoznačné.
Režim `statistical_basis` přijme jen zvolený základ A, B nebo S.

## Import

GUI: Allowables… → Import…

CLI, z kořene pracovního stromu:

```powershell
.\.venv\Scripts\python.exe -m jointbution import-library SOURCE.joint libraries\mil_hdbk_5j_rt.json --output TARGET.joint --snapshot-id SNAPSHOT
```

Příkaz vloží ověřený snímek do jiného `.joint`. Zdrojový projekt ani knihovna
se nepřepisují. Import neprovádí pevnostní kontrolu.

## Rozhodnutí uživatele

Soubor je zrušená příručka. Není to aktuální allowable MMPDS ani řízený
snímek výrobce. Použití těchto hodnot je inženýrské rozhodnutí
uživatele.

## Licencovaný profil MMPDS-03

`tools/build_handbook_library.py` skládá knihovnu z CSV ve stejném sloupkovém
tvaru jako `libraries/sources/mil_hdbk_5j_rt.csv`. Profil `mil-hdbk-5j` má
výchozí cesty veřejného přepisu v tomto repozitáři. Profil `mmpds-03` je
licencovaná příručka: nemá veřejnou URL ani výchozí cesty. CSV a JSON se
předávají výslovně a obě cesty musí být mimo kořen tohoto repozitáře. Cesta
uvnitř kořene skončí návratovým kódem 2 a soubor se nezapíše. Nástroj
netiskne místní cestu. Licencovaná knihovna do gitu nevstupuje.

```powershell
.\.venv\Scripts\python.exe tools\build_handbook_library.py --profile mmpds-03 --csv <private>/handbook.csv --library <private>/mmpds-03-rt.json --write
.\.venv\Scripts\python.exe tools\build_handbook_library.py --profile mmpds-03 --csv <private>/handbook.csv --library <private>/mmpds-03-rt.json --check
```

`tools/build_mil_hdbk_5j_library.py` zůstává obal profilu `mil-hdbk-5j`.

Vložení veřejné knihovny MIL-HDBK-5J a licencované knihovny MMPDS-03 pro
stejný materiál dává `AMBIGUOUS`. Matcher prioritu zdroje nepřidává; uživatel
volí, kterou knihovnu vloží. Rozhodnutí vlastníka 2026-10-27.
