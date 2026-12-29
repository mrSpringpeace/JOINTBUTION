#import "style.typ": *
#show: manual.with(title: "User Guide", subtitle: "Pages, windows, results, reports and files", chapters-on-new-pages: false)
#let lc = "fitting_load_cases"

= About this guide

JOINTBUTION distributes the load of a joint to its fasteners and checks the strength of the fasteners and of the joined parts. It covers riveted, bolted and stud joints of aluminium alloy and steel, loaded in the plane of the joint and, for bolts and studs, also in tension.

This guide describes the program page by page. If you have not used it yet, go through the _Quick Guide_ first. The equations and their sources are in the _Theory Manual_, and complete calculations are in the _Worked Examples_.

Names printed in *bold* are the names in the program. The guide follows the English interface; the language is changed with #path("menu.settings", "menu.language") and the appearance with #path("menu.settings", "menu.theme").

== What a calculation needs

#figure(
  data-table(columns: (auto, 1fr, 1fr),
    table.header([*Step*], [*Where*], [*What you get*]),
    [1. Fasteners], [page #ui("page.fasteners")], [positions and shares],
    [2. Loads], [page #ui("page.loads"), #ui("dialog.load_sets_title")], [force in every fastener],
    [3. Joint topology], [page #ui("page.members")], [parts, thicknesses, holes and edges for the checks],
    [4. Allowables], [page #ui("page.allowables")], [strength values with their source],
    [5. Tension and preload], [#ui("dialog.tension_title"), #ui("dialog.preload_title")], [tension checks of bolts; only when the joint has them],
  ),
  caption: [Steps from an empty project to a verdict.],
)

Steps 1 and 2 are enough for the forces. Without steps 3 and 4 the program says #ui("verdict.not_assessed").

= Working area

#marked("window_forces", [The window with the combination All of the example "Fitting with four load cases and three combinations". Coordinates are switched on.], (
  (0.08, 0.075), (0.007, 0.42), (0.25, 0.095), (0.46, 0.14), (0.965, 0.115), (0.535, 0.045),
))

+ The toolbar.
+ The rail with the input pages.
+ The input page. The page shown is #ui("page.loads").
+ The drawing of the joint.
+ The results.
+ The load set that the page, the drawing and the tab #ui("tab.forces") show.

== Drawing

The drawing shows the joint in the plane X–Y, with the scale in millimetres along the left and bottom edge. X points to the right and Y up. Fasteners are circles, entered forces and moments are orange, calculated forces in the fasteners are blue.

The largest load gets the longest arrow and a small load keeps a visible size, so the length is not proportional to the force. Read the values in the tables.

The wheel changes the scale and dragging moves the drawing. #path("menu.edit", "action.fit") shows the whole joint again. #path("menu.edit", "action.coordinates") writes the coordinates next to every fastener and load.

== Rules for input

- *Units.* The window uses N, mm, MPa, N·mm and °C. The unit is in the head of every column. Torque in the preload window is in N·m.
- *Decimal numbers* are written with a point.
- *A blank cell is a missing value.* It is never replaced by zero or by a usual value. If a check needs it, the check is not evaluated and says what is missing. Write 0 when you mean zero.
- *Loads are ultimate loads.* The program adds no factor of safety. Only the preload checks work with the limit load, which they get from a ratio that you enter.
- *Identifiers* such as F1 or L1 must be unique and without spaces at the ends. Results and reports use them.
- *Undo.* Every change, also a whole window confirmed with #ui("button.ok"), is one step of #ui("action.undo") (#kbd("Ctrl+Z")) and #ui("action.redo") (#kbd("Ctrl+Y")).

== Signs

- A positive moment #ui("column.mz") turns counter-clockwise in the drawing.
- Angles are measured from +X counter-clockwise.
- The axis Z points out of the drawing towards you. A positive #ui("column.fz_n") pulls the fasteners.
- The force shown for a fastener is the force that the loaded part passes into it. The sum of these forces equals the entered load.

= Project and method

The page #ui("page.project") holds the #ui("label.project_name"), the #ui("label.project_id") and the #ui("label.analysis_method"). The examples also show their note here.

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Method*], [*When to use it*]),
    ui("method.r0"), [The share of a fastener follows from its #ui("column.weight"). Equal weights mean equal fasteners. For different fasteners the usual weight is the shear area, or the area times the number of shear planes. Only the ratio of the weights matters.],
    ui("method.r1"), [The share follows from the stiffness #ui("column.stiffness") that you enter in N/mm. Use it when you know the stiffness from a test, a detailed model or a verified formula. The result also has the displacements of the group; the window shows the forces, and the displacements are in the output of the command `solve`.],
  ),
  caption: [Methods of load distribution.],
)

The stiffness is never derived from the weight. When you switch to the second method, every fastener must have its own value, otherwise the calculation is refused.

A project imported from an older `.nyt` file has the method #ui("method.legacy"). It cannot be chosen for a new project.

= Fasteners

The page #ui("page.fasteners") has one row per fastener: #ui("column.id"), the coordinates #ui("column.x_mm") and #ui("column.y_mm"), the #ui("column.weight") and the stiffness. #ui("button.add") puts a new fastener at the origin and #ui("button.remove") deletes the selected one. The origin may be anywhere; the program finds the centre of the group itself.

A new project starts with four fasteners in a square, so that there is something to edit.

#note[A fastener added later is not yet known to the joint topology. The page #ui("page.members") then says #ui("topology.status.needs_reconciliation"). Open the topology, complete its data and confirm.]

= Loads

== Forces and moments in the plane

The page #ui("page.loads") has two tables. #ui("group.forces") holds the components #ui("column.fx_n") and #ui("column.fy_n") and the point where the force acts. #ui("group.free_moments") holds moments that belong to no point. A force away from the centre of the group makes its own moment; do not enter that moment again.

== Load cases and combinations <cases>

The button #ui("button.edit") next to #ui("label.load_set"), or #path("menu.analysis", "action.edit_load_sets"), opens the window in the next figure.

#picture("load_sets", [Four load cases and three combinations.], width: 88%)

A *load case* has its own forces, moments, tension and, if needed, temperature. A *combination* is a sum of load cases, each multiplied by its factor. In the figure, Pull + Side is $1 dot "Pull" + 1 dot "Side"$, Pull - Side has the factor −1 and All is $1 dot "Pull" + 0.5 dot "Side" + 1 dot "Lift" + 1 dot "Twist"$. A blank factor leaves the case out.

+ Add the cases with #ui("button.add_case") and name them.
+ Add the combinations with #ui("button.add_combination") and write the factors.
+ Confirm with #ui("button.ok").
+ Choose a case in #ui("label.load_set") and enter its loads on the page #ui("page.loads"). Repeat for every case.

The page shows the loads of the selected set. For a combination they are already multiplied by the factors and cannot be edited, because they belong to the cases.

*The program calculates all load cases and all combinations at once* and assesses each of them alone. The selected set only decides what the page, the drawing and the tab #ui("tab.forces") show. If a load case is only a building block of combinations and never acts alone, remember that it still takes part in the envelope.

=== Temperature of a load set

A blank #ui("column.temperature_c") takes the temperature of the joint, which is entered in the topology. A combination takes the temperature that its cases share. If the cases differ, the program does not choose for you: the checks stay without strength values until the combination states its own temperature. Use the one that gives the lower strength.

== Tension <tension>

Tension is entered with the button #ui("action.edit_tension") on the page #ui("page.loads"). The window needs a defined joint topology.

#picture("tension_loads", [The tab #ui("tab.axial_loads"): one row for each load case.], keep: 0.56)

There are two ways, and they can be combined:

- *Tension per fastener*, the columns P. Use it for forces from a finite element model.
- #ui("column.fz_n"), #ui("column.mx_nmm") and #ui("column.my_nmm") about the centroid of the group. The program divides #ui("column.fz_n") equally and turns the moments into tension about a heel line. The three values are entered together.

A blank row means that the tension is not stated. As soon as one load case states it, the others must state it too; a case without tension gets zeros. The example does exactly that for Pull, Side and Twist.

The columns F are the tension in the net section of a layer. They are needed only when the net section takes an entered force instead of the sum of the fastener loads.

=== Heel line

#picture("tension_heel", [The tab #ui("tab.heel_axes").], width: 72%, keep: 0.52)

Under a moment the part lifts on one side and leans on the other. The heel line is the line about which it turns, usually the edge of the part or the row of fasteners next to it. Enter a point and the #ui("column.direction_deg"). Seen from +Z, the lifted side is to the left of the direction. The line in the figure goes through Y = −40 mm with the direction 0°, so everything above it is lifted. This is the line for a positive #ui("column.mx_nmm").

For a moment of the opposite sign add a second line on the other side, with the direction 180°. A line is used only for a moment that points in its direction.

=== Data of the bolts

#picture("tension_fasteners", [The tab #ui("tab.tension_fasteners").], width: 72%, keep: 0.70)

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Column*], [*Meaning*]),
    ui("column.hole_mm"), [Diameter of the hole. Bearing, shear-out and net section need it. A hole without clearance has the diameter of the fastener.],
    ui("column.tensile_area"), [Tensile stress area of the thread. Needed when the library has no tension capacity of the fastener.],
    ui("column.preload_max"), [Largest preload. Write 0 for a bolt without preload. Leave it blank when you use the window #ui("dialog.preload_title").],
    ui("column.load_fraction"), [Part of the outer tension that a preloaded bolt feels, between 0 and 1.],
  ),
  caption: [Data of the fasteners for tension and holes.],
)

= Joint topology

The page #ui("page.members") describes what the fasteners join. The button #ui("button.edit") opens a window with six tabs. Fill them from the left; each tab offers what the previous ones defined.

== Members

#picture("topology_members", [The tab #ui("topology.tab.members").], keep: 0.42)

A member is one joined part. The #ui("topology.column.material_family"), #ui("topology.column.designation"), #ui("topology.column.product_form"), #ui("topology.column.condition") and #ui("topology.column.direction") decide which strength values apply. They must be written *exactly* as in the library, for example the designation 2024, the form sheet and the condition T3 as three separate entries.

== Stack

#picture("topology_stack", [The tab #ui("topology.tab.stack").], keep: 0.44)

Layers are listed in the order in which they lie on each other. Each has a member and a thickness. The program supports two layers in single shear, and three layers in double shear when the two outer layers are of the same material and thickness. Anything else is reported as #ui("shear.applicability.out_of_scope").

#ui("topology.label.design_temperature") applies to all load sets that state no temperature of their own. A blank temperature is a missing input, not room temperature.

== Fasteners and shear planes

#picture("topology_fasteners", [The tab #ui("topology.tab.fasteners").], keep: 0.55)

The #ui("topology.column.kind") is a bolt, a rivet or a stud. The diameter is the nominal diameter of the shank. #ui("topology.column.thread_minor_area_mm2") is the smallest area of the thread and is needed only where the thread lies in a shear plane. That is chosen on the tab #ui("topology.tab.planes"), separately for each plane.

#caution[When a thread reaches into the hole of a layer, bearing of that layer is not evaluated, because the length that carries the load is not known.]

== Edge distances

#picture("topology_edges", [The tab #ui("topology.tab.edges").], keep: 0.66)

The distance e is measured from the centre of the hole to the nearest edge of the layer. The #ui("topology.column.edge_normal_deg") is the direction from the hole to that edge. Leave it blank when you are not sure: the whole force is then assumed to act towards the edge, which is on the safe side. With the angle, only the component towards the edge counts.

== Net section

#picture("topology_section", [The tab #ui("topology.tab.net_section").], keep: 0.30)

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Column*], [*Meaning*]),
    ui("topology.column.net_section_geometry"), [#ui("enum.net_section_geometry.straight_row"): width W and the number of holes n. #ui("enum.net_section_geometry.staggered_paths"): width W and the direction of tension; the program looks for the weakest path between the holes. #ui("enum.net_section_geometry.authored_net_area"): you enter the area.],
    ui("topology.column.tension_source"), [#ui("enum.net_section_tension_source.fastener_load_sum"), which is on the safe side, or #ui("enum.net_section_tension_source.authored") when you know the force in the layer. With more load cases this force is entered for each case with the tension of the fasteners.],
    ui("topology.column.reduction_source"), [One of four curves of the ECSS handbook for aluminium alloys, or your own factor $K_R$. The curves do not cover steel.],
  ),
  caption: [Columns of the net section.],
)

= Allowables

An allowable is a strength value together with its source, revision, material, product form, range of thickness and temperature, and statistical basis. The program accepts only values from a library, so that every number in a report can be traced.

#picture("allowables", [The window #ui("allowables.dialog_title").], width: 92%)

+ Press #ui("allowables.button.import") and choose a library file. The program checks it and stores a copy inside the project. The project then no longer depends on the file.
+ Choose the basis. #ui("allowables.radio.single_value") accepts a value of any basis, but only when exactly one fits. #ui("allowables.radio.statistical_basis") uses only the basis that you select. Press #ui("allowables.button.apply").
+ Look at the table #ui("allowables.group.matches"). It shows for every part which value was found, and if none, why.

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Status*], [*What to do*]),
    ui("allowables.status.matched"), [Exactly one value fits.],
    ui("allowables.status.no_match"), [Compare the description of the member with the library, letter by letter, and check the thickness and temperature.],
    ui("allowables.status.ambiguous"), [Several values fit. Select a statistical basis, or remove one of two libraries with the same material.],
    ui("allowables.status.missing_project_input"), [The project lacks something needed for the choice, most often the design temperature.],
  ),
  caption: [Results of the search for a strength value.],
)

Not every row has to be matched. A part needs only the properties of the checks that apply to it.

== Library supplied with the source code

The file `libraries/mil_hdbk_5j_rt.json` holds room-temperature values of 2024-T3 and 7075-T6 sheet and of AISI 4130 transcribed from MIL-HDBK-5J. The handbook is cancelled and was superseded by MMPDS, so the use of these values is your engineering decision. They apply from 15 °C to 30 °C. The library has no values for fasteners.

== Your own library

A library is a JSON file. The simplest way is to transcribe your table to a CSV and build the library with `tools/build_handbook_library.py`; the CSV of the supplied library in `libraries/sources` is a pattern.

= Preloaded bolts

The window #path("menu.analysis", "action.edit_preload") adds five checks for bolts and studs with a preload: separation of the joint, slip, yield of the bolt, crushing under the head and stress at tightening. It is optional. A project without it is not affected.

#picture("preload", [The window #ui("dialog.preload_title") with a preload stated by force and scatter.], width: 62%, keep: 0.83)

The upper part belongs to the whole joint. The #ui("preload.factor.ultimate_to_limit_ratio") divides the entered loads, because these checks use the limit load. The factors have no default value. A check that you do not need is switched off on the right; the report lists it as not required.

The table has one column for each bolt. #ui("preload.field.method") decides which rows apply:

- #ui("enum.preload_method.nominal_preload"): the nominal force, its scatter Γ and the tolerance of the torque.
- #ui("enum.preload_method.tightening_torque"): the torque, its tolerance, the geometry of the thread and the lowest and highest friction. The scatter is not entered, because the limits of friction already contain it. Only this way gives the stress at tightening.

Rows that do not apply show a dash. Losses and gains that do not occur are entered as 0. Scatter, tolerance and relaxation are fractions, so 25 % is written as 0.25.

#ui("preload.field.scatter_basis") says what the scatter rests on. Without a test the program requires at least 0.25 for a lubricated bolt and 0.35 for a dry one.

#picture("window_preloaded", [Checks of a preloaded M12 bolt. The details of the selected row are under the table.])

= Results

Press #ui("button.run") or #kbd("F5"). The calculation runs in the background; the state is at the bottom left of the window. After any change of the input the result disappears and must be calculated again.

== Verdict

The field at the top right is the verdict over all load sets, with the least reserve factor, its check, place and load set next to it.

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Verdict*], [*Meaning*]),
    ui("verdict.pass"), [Every required check was evaluated in every load set and passes.],
    ui("verdict.fail"), [At least one check fails. Other checks may still be missing.],
    ui("verdict.incomplete"), [Nothing fails so far, but at least one required check could not be evaluated. This is not a pass.],
    ui("verdict.not_assessed"), [The forces are calculated, but the topology or the strength values are not defined.],
    ui("verdict.none"), [There is no result for the present input.],
  ),
  caption: [Verdicts.],
)

== All load sets <envelope>

#picture("window_load_cases", [The envelope over four load cases and three combinations.])

With #ui("button.view_envelope") the tab #ui("tab.assessment") has one row for each check. It shows the lowest reserve factor and the #ui("joint.column.governing_load_set"), the load set that gives it. The subject F1:L2 means fastener F1 in layer L2.

In the figure the shear of bolt F2 is governed by Pull + Side with RF #rf(lc, "fastener_shear:F2", case: "Pull + Side"), and the shear of bolt F6 by Pull - Side with the same value on the other side of the joint. Double-click a row to open the check in its governing load set.

== Selected load set

With #ui("button.view_selected") the table shows the load, the allowable load and RF of every check in the set chosen in the toolbar. Select a row to see its method and intermediate values under the table. If a check was not evaluated, the same place lists what is missing.

== Forces

The tab #ui("tab.forces") lists the components and the size of the force in every fastener for the selected set. Below it is the method, the identification of the input and the balance: the difference between the sum of the forces and the load. It should be zero or a rounding error.

== When a check is not evaluated

#figure(
  data-table(columns: (1fr, 1.2fr),
    table.header([*Message*], [*Remedy*]),
    ui("joint.missing.hole_diameter"), [Enter #ui("column.hole_mm") in #ui("dialog.tension_title").],
    ui("joint.missing.edge_distance"), [Enter e on the tab #ui("topology.tab.edges").],
    ui("joint.missing.bearing_t_over_d_outside_0_25_0_50"), [The bearing values of the handbook do not apply to such a thin or thick layer. Use a value valid for your joint and assess bearing outside the program.],
    ui("joint.missing.bearing_e_over_d_below_1_5"), [Make the edge distance longer. Handbook values must not be used below 1.5.],
    ui("joint.missing.net_section_geometry"), [Fill the row of the layer on the tab #ui("topology.tab.net_section").],
    ui("joint.missing.fsu.no_match"), [Compare the material of the part with the library in #ui("allowables.dialog_title").],
    ui("joint.missing.fsu.estimated_from_ftu"), [The library has no shear strength. The estimate shows the order of RF and can fail the check, but it cannot pass it.],
    ui("joint.missing.axial_load"), [Another load case states tension. Write zeros for the cases without it.],
    ui("joint.missing.heel_axis"), [Add a heel line with the direction of the moment.],
    ui("joint.missing.reversed_fastener_tension"), [A combination has a negative factor. Enter the tension as #ui("column.fz_n"), #ui("column.mx_nmm") and #ui("column.my_nmm").],
    ui("joint.missing.rivet_tension_method"), [Rivets in tension are not covered.],
  ),
  caption: [The most frequent messages.],
)

= Reports and files

== Reports

#path("menu.file", "menu.export") writes the calculated result:

- #ui("action.export_html") and #ui("action.export_pdf") contain the identification of the project, the inputs, the forces in every load set, every check with its intermediate values, the envelope and the sources of the methods and strength values.
- #ui("action.export_csv") has one row for each check in each load set. With the Czech interface it uses a semicolon and a decimal comma, otherwise a comma and a decimal point.

The language of the report is the language of the interface.

== Project files

A project is saved as a `.joint` file. It is a readable JSON text and contains everything the calculation needs, including the copies of the libraries. It does not contain results; they are calculated again. Files with the extension `.nytx` from earlier versions open as well. A file written by a newer version of the program is refused rather than read with losses.

== Import of older .nyt files

#path("menu.file", "action.import_nyt") reads the positions, forces, moments and weights and saves them as a new project. The strength values, moduli and thicknesses in the old file are kept but not used, because they have no source. The report of the import lists what was kept without being interpreted.

== Examples

#path("menu.file", "menu.examples") opens one of eleven projects. An example opens as a new project without a file, so it can be changed freely.

= Command line

The same calculation runs without the window. The commands are for the Python installation from source.

```powershell
.\.venv\Scripts\python.exe -m jointbution validate PROJECT.joint
.\.venv\Scripts\python.exe -m jointbution solve PROJECT.joint
.\.venv\Scripts\python.exe -m jointbution assess PROJECT.joint
.\.venv\Scripts\python.exe -m jointbution report PROJECT.joint --output REPORT.html
.\.venv\Scripts\python.exe -m jointbution import-library PROJECT.joint LIBRARY.json --output TARGET.joint --snapshot-id NAME
.\.venv\Scripts\python.exe -m jointbution import-nyt SOURCE.nyt --output TARGET.joint --project-id ID
```

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Command*], [*Output*]),
    [`validate`], [Checks the file only.],
    [`solve`], [Forces as JSON; with the stiffness method also the displacements.],
    [`assess`], [Forces and checks as JSON.],
    [`report`], [A report as `.html` or `.csv`. The option `--language cs` before the command writes it in Czech.],
    [`import-library`], [A copy of the project with the library inside.],
    [`import-nyt`], [A new project from an older file.],
  ),
  caption: [Commands.],
)

The exit code is 0 whenever the output was produced. A joint that fails is not an error of the command: read the verdict in the output.

= What the program does not do

- It takes the joined parts as rigid in the plane of the joint. In a long joint of flexible sheets the end rows carry more than this model shows.
- It does not calculate bolt bending, prying, thread engagement, inserts, fatigue or bypass stress.
- It does not assess rivets in tension.
- The checks of preloaded bolts are not a proof to EN 17976 or VDI 2230.
- It does not judge whether a strength value may be used for your product. That remains your responsibility.
