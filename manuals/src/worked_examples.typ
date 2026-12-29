#import "style.typ": *
#show: manual.with(title: "Worked Examples", subtitle: "The eleven shipped projects with hand calculations", depth: 2, chapters-on-new-pages: false)
#let task(question, steps: none, result: none, why: none, limits: none) = {
  block(width: 100%, inset: 9pt, fill: rgb("#f1f4f8"), spacing: 1.2em, question)
  if steps != none { par(first-line-indent: 0pt)[*Input.* #steps] }
  if result != none { par(first-line-indent: 0pt)[*Result.* #result] }
  if why != none { par(first-line-indent: 0pt)[*By hand.* #why] }
  if limits != none { par(first-line-indent: 0pt)[*What to take from it.* #limits] }
}

= How to use the examples

Every example is in #path("menu.file", "menu.examples"). It opens as a new project; press #kbd("F5") to calculate it. The page #ui("page.project") shows a note with the source and the expected result.

The numbers printed as results are taken from a calculation of the shipped file. The hand calculation next to them follows an independent way, so that you can check both.

#figure(
  data-table(columns: (1.5fr, 1fr, 1.1fr),
    table.header([*Example*], [*Source*], [*Shows*]),
    ui("example.ecss_eccentric_group"), [ECSS handbook], [forces from an eccentric load],
    ui("example.ecss_net_section"), [ECSS handbook], [weakest path between holes],
    ui("example.ecss_preloaded_joint"), [ECSS handbook], [preload by torque, slip],
    ui("example.nasa_bracket_tension"), [NASA method, made-up numbers], [tension from a moment],
    ui("example.nasa_preloaded_m12"), [NASA method, made-up numbers], [preload by force and scatter],
    ui("example.mil_riveted_lap_joint"), [MIL-HDBK-5J sheet, rest made up], [library values, two load cases],
    ui("example.fitting_load_cases"), [made up], [load cases, combinations, envelope],
    ui("example.double_shear_bolts"), [made up], [double shear],
    ui("example.square_group_moment"), [closed form], [pure moment],
    ui("example.unequal_stiffness"), [closed form], [stiffness method],
    ui("example.overloaded_joint"), [made up], [a joint that fails],
  ),
  caption: [The shipped examples.],
)

#caution[Strength values marked as made up are not allowables. The values of MIL-HDBK-5J come from a cancelled handbook.]

= Distribution of forces

== Pure moment on a square group
#let sq = "square_group_moment"
#task(
  [Four equal fasteners at (±20, ±20) mm carry a free moment of 32 N·m. What force does each of them take, and in which direction?],
  steps: [Four fasteners with the weight 1. One row in #ui("group.free_moments"), 32 000 N·mm. No force.],
  result: [Every fastener carries #val(sq, "SW.f", digits: 1, unit: "N"). Fastener SW at (−20, −20) has $F_x$ = #val(sq, "SW.fx", unit: "N") and $F_y$ = #val(sq, "SW.fy", unit: "N").],
  why: [All fasteners are at the same distance $r = 20 sqrt(2) = 28.28 "mm"$ from the centre, so $F = M \/ (4 r) = 32000 \/ 113.1 = 282.8 "N"$, perpendicular to the radius. A positive moment turns counter-clockwise, therefore the lower left fastener is pushed to the right and down.],
  limits: [The simplest check of the sign of a moment. The verdict is #ui("verdict.not_assessed"), because the example has no topology.],
)

== Two fasteners of unequal stiffness
#let un = "unequal_stiffness"
#task(
  [Two connectors with the stiffness 1000 N/mm and 3000 N/mm stand at X = −20 mm and X = +20 mm. A force of 8000 N along Y acts at X = +10 mm. How is it divided?],
  steps: [The method #ui("method.r1") and the stiffness of each fastener in the column #ui("column.stiffness").],
  result: [F1 carries #val(un, "F1.fy", unit: "N") and F2 carries #val(un, "F2.fy", unit: "N").],
  why: [The stiffness centre is at $(1000 dot (-20) + 3000 dot 20) \/ 4000 = 10 "mm"$. The force acts there, so the part does not turn and both connectors move by $8000 \/ 4000 = 2 "mm"$. Forces are $1000 dot 2$ and $3000 dot 2$.],
  limits: [A stiffer fastener attracts load. Move the force to X = 0 and a rotation appears.],
)

== Eccentric load on six fasteners
#let ec = "ecss_eccentric_group"
#task(
  [Six equal fasteners are loaded by 20 000 N and 10 000 N, 75 mm from their centre. Which fastener carries the most? The task is section 9.5.3 of ECSS-E-HB-32-23A Rev.1.],
  steps: [Two forces at the point given in the handbook, equal weights.],
  result: [Fastener c carries the most, #val(ec, "c.f", unit: "N"), with the components #val(ec, "c.fx", unit: "N") and #val(ec, "c.fy", unit: "N").],
  why: [The direct share is $20000 \/ 6 = 3333 "N"$ and $-10000 \/ 6 = -1667 "N"$. The handbook gives 4134 N from the moment on fasteners b, c, d, e and 1452 N on f and g. When the direct share is subtracted from the result of the program, the same values remain.],
  limits: [Direct and moment shares are added as vectors. Adding their sizes would give an exaggerated force.],
)

= Load cases and combinations

== Fitting with four load cases and three combinations
#let lc = "fitting_load_cases"

#block(width: 100%, inset: 9pt, fill: rgb("#f1f4f8"), spacing: 1.2em)[A fitting is held by six bolts of 8 mm. Four loads can act on it, alone or together. Which load governs which check, and what is the least reserve factor?]

The bolts stand at X = ±25 mm and Y = −40, 0 and 40 mm. The load cases are:

#figure(
  data-table(columns: (auto, 1fr, auto),
    table.header([*Load case*], [*Load*], [*Temperature*]),
    [Pull], [24 000 N along X in the centre], [20 °C],
    [Side], [9000 N along Y at X = 60 mm], [20 °C],
    [Lift], [#ui("column.fz_n") 20 000 N and #ui("column.mx_nmm") 2 000 000 N·mm], [20 °C],
    [Twist], [moment −300 000 N·mm about Z], [40 °C],
  ),
  caption: [Load cases of the example.],
)

The combinations are Pull + Side, Pull - Side, where the side load acts the other way with the factor −1, and All = Pull + 0.5 Side + Lift + Twist.

=== Forces of the load cases by hand

The sum of squared distances from the centre is $6 dot 25^2 + 4 dot 40^2 = 10150 thin "mm"^2$. For bolt F2 at (25, −40):

- Pull: $24000 \/ 6 = 4000 "N"$ along X.
- Side: the force makes the moment $9000 dot 60 = 540000 "N·mm"$ about the centre. Per millimetre of distance it gives $540000 \/ 10150 = 53.2 "N/mm"$, so $F_x = 53.2 dot 40 = 2128 "N"$ and $F_y = 9000 \/ 6 + 53.2 dot 25 = 2830 "N"$.
- Twist: $-300000 \/ 10150 = -29.6 "N/mm"$, so $F_x = -1182 "N"$ and $F_y = -739 "N"$.
- Lift has no force in the plane.

#let row(name) = ([#name], val(lc, "F2.fx", case: name), val(lc, "F2.fy", case: name), val(lc, "F2.f", case: name), val(lc, "F6.fx", case: name), val(lc, "F6.fy", case: name), val(lc, "F6.f", case: name))
#figure(
  data-table(columns: 7, align: (left, right, right, right, right, right, right),
    table.header([*Load set*], [*F2 $F_x$*], [*$F_y$*], [*$|F|$*], [*F6 $F_x$*], [*$F_y$*], [*$|F|$*]),
    ..row("Pull"), ..row("Side"), ..row("Lift"), ..row("Twist"), ..row("Pull + Side"), ..row("Pull - Side"), ..row("All"),
  ),
  caption: [Forces of bolts F2 and F6 in newtons, from the program.],
)

A combination is the sum of its rows. For F2 in Pull + Side it is $4000 + 2128$ and $0 + 2830$. In All it is $4000 + 0.5 dot 2128 + 0 - 1182 = 3882 "N"$ and $0.5 dot 2830 - 739 = 676 "N"$.

=== Tension in the case Lift

The heel line goes through the lower row, Y = −40 mm. The distances of the other rows are 40 mm and 80 mm and each has two bolts. The upper bolts F5 and F6 carry

$ P = 20000 / 6 + (2000000 dot 80) / (2 dot (40^2 + 80^2)) = 3333 + 10000 = 13333 "N". $

The program gives #val(lc, "fastener_tension:F6.tension", case: "Lift", unit: "N").

=== Which load governs

#picture("window_load_cases", [The envelope of the example.])

#figure(
  data-table(columns: (1fr, auto, auto, 1.4fr),
    table.header([*Check*], [*RF*], [*Governing set*], [*Why*]),
    [Shear of F2], rf(lc, "fastener_shear:F2", case: "Pull + Side"), [Pull + Side], [pull and side load add up on this side],
    [Shear of F6], rf(lc, "fastener_shear:F6", case: "Pull - Side"), [Pull - Side], [the opposite side load loads the opposite bolt],
    [Shear-out of F2 in L1], rf(lc, "edge_shear_out:F2:L1", case: "Pull + Side"), [Pull + Side], [follows the force of the bolt],
    [Net section of L1], rf(lc, "net_section_tension:L1", case: "Pull + Side"), [Pull + Side], [sum of the bolt forces],
    [Tension of F6], rf(lc, "fastener_tension:F6", case: "Lift"), [Lift], [All has the same tension],
    [Shear and tension of F5], rf(lc, "fastener_interaction:F5", case: "All", digits: 3), [All], [both act together only here],
  ),
  caption: [Lowest reserve factors.],
)

The joint passes. The least reserve factor, #rf(lc, "fastener_interaction:F5", case: "All", digits: 3), belongs to a combination whose shear alone is far from the highest: this is why every load set is assessed separately and as a whole. Taking the highest shear of one case and the highest tension of another would describe a load that never acts.

By hand for F5 in All: the shear ratio is $4200 \/ 27143 = 0.155$ and the tension ratio $13333 \/ 32940 = 0.405$. The number λ that solves $(0.155 lambda)^2.5 + (0.405 lambda)^1.5 = 1$ is 2.34.

=== Details worth noticing

- The cases Pull, Side and Twist have the tension written as zeros. With a blank row the bolts would be reported as incomplete, because Lift states tension and the others would not.
- The combination All has its own temperature. Its cases have 20 °C and 40 °C and the program does not choose between them. Delete the temperature of All and look at the messages.
- Pull - Side has the same least values as Pull + Side, only on the other bolts. The joint is symmetrical about X.

= Joints with a topology

== Riveted lap joint with library values
#let mil = "mil_riveted_lap_joint"
#task(
  [Eight rivets of 4.8 mm join two sheets of 2024-T3. The joint is loaded by tension, by shear, and by tension with 0.7 of the shear. Does it hold?],
  steps: [Sheet values are from MIL-HDBK-5J, B basis. The load cases Tension and Shear and the combination Combined.],
  result: [It passes. The least reserve factor is #rf(mil, "fastener_shear:F8", case: "Combined") in the shear of rivet F8 in the combination. Under tension alone the same rivet has #rf(mil, "fastener_shear:F8", case: "Tension") and under shear alone #rf(mil, "fastener_shear:F8", case: "Shear").],
  why: [Shear strength of one rivet is $260 dot pi dot 4.8^2 \/ 4 = 4705 "N"$. Rivet F8 carries #val(mil, "F8.f", case: "Combined", unit: "N") in the combination.],
  limits: [The combination is worse than either case. Rivet F1 is the opposite: the two loads nearly cancel in it and its reserve factor grows to #rf(mil, "fastener_shear:F1", case: "Combined", digits: 1).],
)

== Double shear: fork and lug
#let ds = "double_shear_bolts"
#task(
  [A lug of 6 mm between two plates of a fork is held by two bolts of 12 mm. The load is 60 kN. What governs?],
  steps: [Three layers in the stack. The outer two are of the same material and thickness, so the program recognises symmetrical double shear.],
  result: [The net section of the lug, RF #rf(ds, "net_section_tension:L2"). Shear of the bolts has #rf(ds, "fastener_shear:F1"), bearing of the lug #rf(ds, "member_bearing:F1:L2") and bearing of the fork #rf(ds, "member_bearing:F1:L1").],
  why: [One bolt carries 30 kN, each of its two shear planes 15 kN: $"RF" = 113.1 dot 540 \/ 15000 = 4.07$. The lug takes the whole 30 kN: $900 dot 12 dot 6 \/ 30000 = 2.16$.],
  limits: [In double shear the planes and the outer plates carry one half, the middle layer everything.],
)

== A joint that fails
#let bad = "overloaded_joint"
#task(
  [Four bolts of 5 mm, 22 kN, a sheet of 1.5 mm with the holes 8 mm from the edge. Where is the weak place?],
  steps: [The example of the _Quick Guide_.],
  result: [#ui("verdict.fail"). Shear-out of the thin sheet has RF #rf(bad, "edge_shear_out:F1:L1"), bearing #rf(bad, "member_bearing:F1:L1") and its net section #rf(bad, "net_section_tension:L1").],
  why: [Bearing: $656 dot 5 dot 1.5 \/ 5500 = 0.89$, where 656 MPa is interpolated between the values for e/D 1.5 and 2.0. Shear-out: $2 dot (8 - 2.5) dot 1.5 dot 250 \/ 5500 = 0.75$.],
  limits: [All three grow with the thickness; shear-out also with the edge distance.],
)

== Net section with staggered holes
#let ns = "ecss_net_section"
#task(
  [A plate 100 × 12.5 mm has four holes of 6 mm that are not in one row. The load is 70 kN. Along which path would it break? The task is section 9.5.2 of ECSS-E-HB-32-23A Rev.1.],
  steps: [The geometry #ui("enum.net_section_geometry.staggered_paths") with the direction of tension 0°.],
  result: [The area lost in holes is #val(ns, "net_section_tension:L1.hole_area", digits: 1, unit: "mm²"), the net area #val(ns, "net_section_tension:L1.net_area", digits: 0, unit: "mm²") and RF #rf(ns, "net_section_tension:L1").],
  why: [The handbook finds the path through holes B and D, 141 mm² and 1109 mm², and a margin of 5.07, that is RF 6.07. The program reads the curve of the factor $K_R$ a little differently; the handbook rounds it to 0.9.],
  limits: [The verdict is #ui("verdict.incomplete"). The handbook states nothing for bearing and shear-out, and the program does not hide it.],
)

= Tension and preload

== Bracket with tension from a moment
#let br = "nasa_bracket_tension"
#task(
  [A bracket is held by eight bolts in four rows. It is pulled off by 4000 N and tilted by a moment of 1200 N·m, and it also carries a shear of 12 000 N. What is the tension in the upper bolts?],
  steps: [#ui("column.fz_n") 4000 N, #ui("column.mx_nmm") 1 200 000 N·mm and a heel line through the lower row.],
  result: [Bolts F7 and F8 carry #val(br, "fastener_tension:F8.tension", unit: "N"), RF #rf(br, "fastener_tension:F8"). Each bolt has #val(br, "F1.f", unit: "N") of shear.],
  why: [NASA RP-1228, printed page 18: $T = F_z \/ 8 + M r \/ sum r^2$. The rows are 40, 80 and 120 mm from the heel line, so $sum r^2 = 2 dot (40^2 + 80^2 + 120^2) = 44800 thin "mm"^2$ and $T = 500 + 1200000 dot 120 \/ 44800 = 3714 "N"$.],
  limits: [The position of the heel line is your decision. A line closer to the bolts gives a higher tension.],
)

== Preloaded M12 bolt
#let m12 = "nasa_preloaded_m12"
#task(
  [An M12 bolt is preloaded to 30 kN nominal, with the scatter 0.25 and the torque tolerance 0.05. The ultimate loads are 12 kN in tension and 1.5 kN in shear. Does the joint stay closed, and does it slip?],
  steps: [#ui("enum.preload_method.nominal_preload"), relaxation 0.05, friction between the layers 0.10, the ratio of ultimate to limit load 1.5.],
  result: [The preload lies between #val(m12, "joint_separation:F1.preload_min", unit: "N") and #val(m12, "joint_separation:F1.preload_max", unit: "N"). Separation has RF #rf(m12, "joint_separation:F1") and slip #rf(m12, "joint_slip:F1").],
  why: [$P_max = 1.05 dot 1.25 dot 30000 = 39375 "N"$ and $P_min = 0.95 dot 0.75 dot 30000 dot 0.95 = 20306 "N"$. Limit loads are 8000 N and 1000 N. Separation: $20306 \/ 8000 = 2.54$. Slip: $0.1 dot 20306 \/ (1000 + 0.1 dot 8000) = 1.13$.],
  limits: [The lowest preload decides separation and slip, the highest decides the strength of the bolt.],
)

== Preloaded M6 bolt tightened by torque
#let m6 = "ecss_preloaded_joint"
#task(
  [An M6 bolt is tightened to 13.65 N·m. What preload can be expected and does friction carry the shear? The task joins sections 7.14.1 and 9.5.1 of ECSS-E-HB-32-23A Rev.1.],
  steps: [#ui("enum.preload_method.tightening_torque") with the friction limits of the handbook. The limit loads 1000 N in tension and 1000 N in shear are entered with the factor 2.3.],
  result: [The preload is between #val(m6, "joint_slip:F1.preload_min", unit: "N") and #val(m6, "joint_slip:F1.preload_max", unit: "N"). Slip fails with RF #rf(m6, "joint_slip:F1"). Bearing, shear and tension pass.],
  why: [The handbook has 4848 N and 12 129 N and the slip margin −0.04. It then treats the joint as a bearing joint. The program uses the slip equation of NASA-STD-5020B, therefore a slightly different number and the same conclusion.],
  limits: [If your joint may slip and carry the load in bearing, switch off #ui("preload.require.require_slip"). The report says that it was not required.],
)
