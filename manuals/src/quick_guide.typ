#import "style.typ": *
#show: manual.with(title: "Quick Guide", subtitle: "One joint from opening to the report", depth: 1, chapters-on-new-pages: false)
#let bad = "overloaded_joint"
#let good = "overloaded_joint_2_5"

= Purpose of the guide

This guide goes once through the whole program on one small joint. You open an example, calculate it, find out why it fails, change one thickness, calculate again and write a report. It takes about a quarter of an hour. No strength data are needed; the example brings its own.

The joint is a lap joint of two sheets with four bolts of 5 mm. A force of 22 kN pulls it apart. All values of the example are made up and must not be used for a design.

= The window

Open the example with #path("menu.file", "menu.examples", "example.overloaded_joint"). It opens as a new project, so the shipped file cannot be overwritten. Then press #ui("button.run") or the key #kbd("F5"). The window looks like @window.

#marked("window_overloaded", [The window after the calculation of the example.], (
  (0.56, 0.047), (0.007, 0.42), (0.25, 0.095), (0.46, 0.30), (0.965, 0.115), (0.76, 0.045),
)) <window>

+ The toolbar: #ui("button.run"), new, open and save, undo and redo, fit the drawing, show coordinates, and the choice of the #ui("label.load_set").
+ The rail with five input pages: #ui("page.project"), #ui("page.fasteners"), #ui("page.loads"), #ui("page.members") and #ui("page.allowables").
+ The selected input page.
+ The drawing. Fasteners are circles, the entered loads are orange and the calculated forces in the fasteners are blue.
+ The results with two tabs, #ui("tab.forces") and #ui("tab.assessment").
+ The least reserve factor and the verdict over all load sets.

= Where the forces come from

Open the page #ui("page.loads"). There is one force, 22 000 N along X, acting at the point X = 0, Y = 0. The page #ui("page.fasteners") shows four fasteners with the same #ui("column.weight"), placed evenly around that point. Each of them therefore carries one quarter.

The tab #ui("tab.forces") confirms it: #val(bad, "F1.fx", unit: "N") in the direction X on every fastener and nothing in the direction Y. The sum of the four forces is the entered load.

= Why the joint fails

The tab #ui("tab.assessment") lists every check. The column #ui("joint.column.reserve_factor") is the reserve factor: the number by which the load can be multiplied until the limit is reached. A check passes when RF is at least 1.

The line at the top says #ui("verdict.fail") and names the worst place: #ui("joint.kind.edge_shear_out") of fastener F1 in layer L1, with RF #rf(bad, "edge_shear_out:F1:L1", digits: 3). Layer L1 is the thin sheet, 1.5 mm. Its bearing fails too, with RF #rf(bad, "member_bearing:F1:L1", digits: 3). The bolts have enough strength in shear, RF #rf(bad, "fastener_shear:F1", digits: 3).

The numbers can be checked by hand. In bearing, the thin sheet can carry the strength for its edge distance times the bolt diameter and the thickness,

$ P_"allow" = 656 dot 5 dot 1.5 = 4920 "N", quad "RF" = 4920 / 5500 = 0.895. $

Press #ui("button.view_selected") and select a row to see what the check used: the load, the allowable load, the strength, the ratio of edge distance to hole diameter and the method.

#note[A yellow line says that tension of the fasteners is not assessed, because no axial load is stated. That is correct here. The program never takes a missing input for zero without saying so.]

= The change

The sheet is too thin, so make it thicker.

+ Open the page #ui("page.members") and press #ui("button.edit").
+ On the tab #ui("topology.tab.stack"), double-click the thickness of layer L1 and write 2.5.
+ Confirm with #ui("button.ok").

The verdict changes to #ui("verdict.none"). A result belongs to the input it was calculated from, so every change of the input removes it. Press #kbd("F5").

= What the change brought

#picture("window_thicker", [The same joint with the sheet L1 of 2.5 mm.])

#figure(
  data-table(columns: 4, align: (left, right, right, left),
    table.header([*Check*], [*L1 1.5 mm*], [*L1 2.5 mm*], [*Reason*]),
    ui("joint.kind.fastener_shear"), rf(bad, "fastener_shear:F1", digits: 3), rf(good, "fastener_shear:F1", digits: 3), [the bolt did not change],
    [#ui("joint.kind.member_bearing"), L1], rf(bad, "member_bearing:F1:L1", digits: 3), rf(good, "member_bearing:F1:L1", digits: 3), [grows with the thickness],
    [#ui("joint.kind.edge_shear_out"), L1], rf(bad, "edge_shear_out:F1:L1", digits: 3), rf(good, "edge_shear_out:F1:L1", digits: 3), [grows with the thickness],
    [#ui("joint.kind.net_section_tension"), L1], rf(bad, "net_section_tension:L1", digits: 3), rf(good, "net_section_tension:L1", digits: 3), [grows with the thickness],
  ),
  caption: [Reserve factors of fastener F1 and layer L1 before and after the change.],
)

The joint passes. The least reserve factor is still in the shear-out of the sheet L1, because its bolts stay only 8 mm from the edge. A longer edge distance would help there; it is entered on the tab #ui("topology.tab.edges").

The forces did not change. The stiffness of the sheets does not enter the distribution, only the positions and weights of the fasteners do.

= A missing input

Open the topology again and delete the edge distance of fastener F1 in layer L1 on the tab #ui("topology.tab.edges"). Calculate. The verdict is now #ui("verdict.incomplete") and the checks of that place say what they lack: #ui("joint.missing.edge_distance"). The program does not guess the value, and it does not report the joint as passed without it. Press #kbd("Ctrl+Z") to take the change back.

= Saving and the report

Save the project with #path("menu.file", "action.save_as"). The file has the extension `.joint`.

A report is written with #path("menu.file", "menu.export"). #ui("action.export_html") and #ui("action.export_pdf") contain the inputs, the forces, every check with its intermediate values, the envelope and the sources of the methods. #ui("action.export_csv") is a table for a spreadsheet. A report always needs a calculated result.

= Where to go next

- The _User Guide_ describes every page and field.
- The _Worked Examples_ go through all shipped projects, among them a fitting with four load cases and three combinations.
- The _Theory Manual_ gives the equations, their sources and their limits.

= Limits to remember

- Loads are entered as *ultimate* loads. No factor of safety is added.
- The joined parts are taken as rigid in the plane of the joint. A long joint with flexible sheets loads its end rows more than this model shows.
- Bolt bending, prying and fatigue are not assessed.
- The values in the examples are examples. Use your own approved data.
