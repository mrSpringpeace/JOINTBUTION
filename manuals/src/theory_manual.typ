#import "style.typ": *
#show: manual.with(title: "Theory Manual", subtitle: "Equations, sources, limits and verification", depth: 2, chapters-on-new-pages: false)
#let m12 = "nasa_preloaded_m12"
#let lc = "fitting_load_cases"
#let bad = "overloaded_joint"

= Scope and conventions

This manual states what the program calculates, from which source each equation comes and where it stops being valid. It is meant for the engineer who reviews a result. The use of the program is described in the _User Guide_.

A calculation has three separate parts: the load is reduced to the centre of the fastener group, the group distributes it to the fasteners, and the checks compare the forces with the strength. Strength never influences the distribution.

== Axes, signs and units

The joint lies in the plane x–y and z points towards the viewer. A positive moment $M_z$ turns counter-clockwise. Angles are measured from +x towards +y. The calculation uses N, mm, MPa = N/mm² and N·mm; other units in a project file are converted on input.

The force of a fastener is the force that passes from the loaded part into the fastener. The sum of these forces equals the applied load.

== Ultimate and limit load

Entered loads are ultimate loads. Checks of the fasteners and parts apply no factor of safety and no fitting factor. The checks of preloaded bolts in chapter 11 use the limit load, that is the ultimate load divided by a ratio that the user enters.

== Reserve factor

The reserve factor RF is the number that multiplies the applied load up to the limit. A check passes when RF ≥ 1, equality included. When the source defines a margin of safety, it equals RF − 1. A zero load passes and has no RF, because the ratio would be infinite.

= Load distribution

== Reduction of the load

For forces $(F_(x,a), F_(y,a))$ at the points $(x_a, y_a)$ and free moments $M_(z,a)$

$ F_x = sum F_(x,a), quad F_y = sum F_(y,a), quad M_O = sum (x_a F_(y,a) - y_a F_(x,a)) + sum M_(z,a), $
$ M_C = M_O - x_C F_y + y_C F_x, $

where C is the centre of the group.

== Rigid group with relative weights (R0) <r0>

The joined parts move against each other as rigid bodies, by a displacement in two directions and a small rotation. Every fastener resists in both directions equally and in proportion to its weight $w_i$:

$ x_C = (sum w_i x_i) / W, quad y_C = (sum w_i y_i) / W, quad W = sum w_i, quad J = sum w_i (X_i^2 + Y_i^2), $
$ Q_(x,i) = w_i / W F_x - w_i / J M_C Y_i, quad Q_(y,i) = w_i / W F_y + w_i / J M_C X_i, $ <distribution>

with $X_i = x_i - x_C$, $Y_i = y_i - y_C$. Direct and moment shares are added as components before the size $Q_i = sqrt(Q_(x,i)^2 + Q_(y,i)^2)$ is taken. Multiplying all weights by the same number changes nothing.

Source: NASA RP-1228, printed page 17, for equal fasteners; the weights are the same solution for connectors of proportional stiffness.

== Rigid group with stiffness (R1)

Each connector has a stiffness $k_i$ in N/mm. Its displacement follows from the motion of the part $q = (u_x, u_y, theta)$ and the force is $Q_i = k_i delta_i$. The equations of equilibrium

$ sum_i B_i^T k_i B_i q = (F_x, F_y, M_O)^T, quad B_i = mat(1, 0, -y_i; 0, 1, x_i) $

are solved directly. The forces agree with @distribution for $w_i = k_i$; the displacements are obtained in addition. The system is scaled by the size of the group, and a poorly conditioned one gives a warning. The program adds no artificial springs.

Fasteners in one line can carry a moment, because each of them resists in both directions. A single position cannot, and a moment on it is an error of the input.

#validity[The parts must be stiff in their plane compared with the fasteners. In a long lap joint of flexible sheets the end rows carry more than the model shows, and the error is not on the safe side. Clearance, friction, slip and bending of the sheets are not modelled. The program does not estimate $k_i$; it must come from a test, a detailed model or a verified formula.]

== Balance

After each calculation the program sums the forces and moments of the fasteners and compares them with the load. The difference is shown with the result. It is only reported and never used to adjust the forces. The relative differences are

$ epsilon_F = (|Delta F|) / max(sum |F_a|, sum |Q_i|, 1 "N"), quad epsilon_M = (|Delta M|) / max(M_"ref", L sum |Q_i|, 1 "N·mm"), $

where $M_"ref" = sum |x_a F_(y,a) - y_a F_(x,a)| + sum |M_(z,a)|$ and $L$ is the largest distance of a fastener from the centre, at least 1 mm. The scales use sums of sizes, so that loads which cancel do not make a rounding error look large.

= Load cases and combinations

A combination is $sum f_j dot "case"_j$. The forces and moments of the cases are multiplied and summed first, and the sum is then distributed and assessed. For forces in the plane the result is the same as the sum of distributed cases, because the model is linear. For tension from a moment it is not, since the lifted side depends on the sign of the total moment (chapter 9).

Every load case and every combination is assessed separately. The envelope then takes for each check the lowest RF and names its load set. It never combines the highest shear of one set with the highest tension of another.

Temperature: a load set uses its own design temperature, or that of the joint. A combination without one uses the temperature its cases share. When they differ, no value is chosen and the checks are not evaluated.

= Strength values

A strength value is accepted only from a library record. The record states the property, value, unit, document, revision, place in the document and its range of validity. The program selects a record when all of these agree with the part: material family, designation, product form, condition, direction, thickness, diameter where stated, and design temperature. Comparison is exact. No value is interpolated in temperature or thickness.

If several records fit, the value is ambiguous and no check uses it. A record that leaves a needed field blank does not fit.

One value may be estimated: when a layer has no $F_"su"$ but exactly one $F_"tu"$, shear-out uses $F_"su" = 0.6 F_"tu"$. The factor has no source for the particular alloy. Therefore the estimate can fail the check, but it cannot pass it.

= Shear of the fastener

Source: NASA-STD-5020B, Eq. 12 and 13. For one shear plane

$ P_"allow" = F_"su" pi D^2 / 4 quad "(shank in the plane)", quad P_"allow" = F_"su" A_m quad "(thread in the plane)", $
$ "RF" = P_"allow" / P_"plane". $

$P_"plane"$ is the whole force of the fastener in single shear and one half in symmetrical double shear. The joint has the RF of its worst plane.

*Example.* Bolt of 5 mm, $F_"su"$ = 540 MPa, force #val(bad, "F1.f", unit: "N"): $540 dot pi dot 5^2 \/ 4 = 10603 "N"$, RF = #rf(bad, "fastener_shear:F1").

#validity[Single shear of two layers, and double shear of three layers whose outer two have the same material and thickness. Other stacks are out of scope. The standard covers threaded fasteners; for a rivet the program uses the same product with the nominal diameter and says so in a warning. Bolt bending is not included.]

= Bearing of the layer

Source: ECSS-E-HB-32-23A Rev.1, section 9.3.4, Eq. 9.3.22 and 9.3.24; strength values according to MIL-HDBK-5J, section 1.4.7.1.

$ P_"allow" = F_"bru" D t, quad "RF" = P_"allow" / F_Q. $

$F_Q$ is the force between the fastener and the layer: the whole force in single shear and in the middle layer of double shear, one half in the outer layers.

$F_"bru"$ depends on the ratio of the edge distance to the hole diameter, $e\/D_h$. Handbooks give it for 1.5 and 2.0. Between them it is interpolated linearly, above 2.0 the value for 2.0 is used, and below 1.5 the check is not evaluated.

The area uses the diameter of the fastener $D$, the ratios use the diameter of the hole $D_h$. Where ECSS itself writes $D_h$ in the area, the smaller $D$ is on the safe side.

*Example.* $e = 8$ mm, $D = D_h = 5$ mm, so $e\/D_h = 1.6$. With 620 and 800 MPa for 1.5 and 2.0, $F_"bru" = 620 + 0.2 dot 180 = 656 "MPa"$. For $t = 1.5$ mm, $P_"allow"$ = #val(bad, "member_bearing:F1:L1.allowable_load", unit: "N") and RF = #rf(bad, "member_bearing:F1:L1").

#validity[$t\/D_h$ from 0.25 to 0.50, the range of the handbook tables. No thread in the hole. The values are for a dry pin. Yield in bearing is checked only under the head of a preloaded bolt.]

= Shear-out to the edge

Source: ECSS-E-HB-32-23A Rev.1, section 9.3.5, Eq. 9.3.26 and 9.3.27.

$ P_"allow" = 2 a_l t F_"su", quad a_l = e - D/2 quad "or" quad a_l = e - D/2 cos 40°, quad "RF" = P_"allow" / F_Q. $

The length is chosen for the whole project in the window #ui("allowables.dialog_title")\; the first one is shorter and is the default. When the direction to the edge is entered, $F_Q$ is the component of the force along it, regardless of its sign, because the two parts of the joint are loaded in opposite directions. Without the direction the whole force is used.

*Example.* $a_l = 8 - 2.5 = 5.5$ mm, $t = 1.5$ mm, $F_"su" = 250$ MPa: $2 dot 5.5 dot 1.5 dot 250 = 4125 "N"$, RF = #rf(bad, "edge_shear_out:F1:L1").

#validity[Required up to $e\/D_h = 2$. Beyond that the handbook does not ask for the check and the program reports it as not applicable. Tearing between neighbouring holes and block tear-out are not covered.]

= Tension of the net section

Source: ECSS-E-HB-32-23A Rev.1, section 9.3.3, Eq. 9.3.18 to 9.3.21 and Figure 9-16.

$ P_"allow" = K_R F_"tu" A_"net", quad A_"net" = W t - A_"holes", quad "RF" = P_"allow" / F. $

For a straight row $A_"holes" = n D_h t$. For staggered holes the program examines every path that proceeds across the plate from hole to hole. Its area is

$ A_"holes" = t D_h [1 + sum max(0, 1 - p^2 / (4 s D_h))], $

where $p$ is the distance of two neighbouring holes of the path along the load and $s$ across it. The largest area governs. The text of the section exchanges the names of the two distances; the figure and the worked example of the handbook are followed.

$K_R$ covers the lower ductility at the holes. It is entered, or read from one of the four curves of Figure 9-16 for aluminium alloys. The curves were read from the figure with an accuracy of about ±0.01. Outside the measured part of a curve no value is given.

The force $F$ is entered, or it is the sum of the forces of all fasteners in the layer. The sum is on the safe side: it adds sizes and leaves nothing for the load that bypasses a row.

*Example.* Section 9.5.2 of the handbook: holes 6 mm, $t$ = 12.5 mm, $W$ = 100 mm. The path through two holes gives $A_"holes"$ = #val("ecss_net_section", "net_section_tension:L1.hole_area", digits: 1, unit: "mm²") and $A_"net"$ = #val("ecss_net_section", "net_section_tension:L1.net_area", unit: "mm²")\; the handbook has 141 and 1109 mm².

#validity[Flat layer in tension without bending. For staggered paths all holes must have the same diameter.]

= Tension of the fastener

== From a force and a moment

Source: NASA RP-1228, printed page 18. $F_z$ is divided equally among $n$ fasteners. The moment turns the part about the heel line, and a fastener on the lifted side at the distance $r_i$ takes

$ P_i = F_z / n + (M r_i) / (sum r_j^2), $

with the sum over the fasteners on the lifted side only. Entered tension per fastener is added. In a combination the forces and moments are summed first. A compressive $F_z$ is taken as zero, with a warning, and does not relieve the bolts.

#validity[Equal fasteners and a stiff part. Prying, which raises the tension when a flexible flange bends, is not included.]

== With preload

Source: NASA-STD-5020B, section 4.4.1, Eq. 6 to 11. A preloaded bolt feels only the part $n phi$ of the outer load until the joint separates. With the largest preload $P_"max"$:

$ P'_"sep" = P_"max" / (1 - n phi), quad P'_"tu" = (P_"tu" - P_"max") / (n phi). $

$P_"tu"$ is the tension capacity of the fastener from the library, or $F_"tu" A_t$ with a warning that it does not cover the nut, insert and head. If the joint separates before the bolt breaks, the bolt then carries the whole load and the limit is $P_"tu"$. Otherwise it is $P'_"tu"$. RF is this limit over the acting tension; preload is not multiplied.

*Example.* $P_"max"$ = #val(m12, "fastener_tension:F1.preload_max", unit: "N"), $n phi$ = 0.2, $P_"tu"$ = #val(m12, "fastener_tension:F1.tension_capacity", unit: "N"). Separation at #val(m12, "fastener_tension:F1.separation_load", unit: "N") comes before rupture at #val(m12, "fastener_tension:F1.rupture_load", unit: "N"), so the limit is $P_"tu"$ and RF = #rf(m12, "fastener_tension:F1").

#validity[Bolts and studs. A rivet in tension stays unevaluated. If any load case states tension, all must.]

= Shear together with tension

Source: NASA-STD-5020B, Eq. 20 and 22. With $R_s$ and $R_t$, the acting shear and tension over their limits, the criterion is

$ R_s^2.5 + R_t^1.5 <= 1 quad "(shank)", quad R_s^1.2 + R_t^2 <= 1 quad "(thread in the shear plane)". $

RF is the number λ that solves

$ (lambda R_s)^a + (lambda R_t)^b = 1. $

The inverse of the left side would not be a multiple of the load, because the exponents differ. Preload is left out of this ultimate check, as the standard does.

*Example.* Bolt F5 of the example with load cases, combination All: $R_s$ = 0.155, $R_t$ = 0.405, λ = #rf(lc, "fastener_interaction:F5", case: "All").

#validity[Bolt bending is not included. The standard asks to consider it when the bolt has clearance in the hole; the program then gives a warning.]

= Preloaded bolts

These checks apply to a bolt or stud with a nut through clamped metal parts, loaded along its axis, with linear behaviour. They follow NASA-STD-5020B and ECSS-E-HB-32-23A Rev.1. They are not a proof to EN 17976 or VDI 2230.

== Preload

*Force and scatter* (NASA Eq. 1 to 4), with the tolerance of the torque $c$, scatter Γ, relaxation $r$ and changes from creep and temperature:

$ P_"max" = (1 + c)(1 + Gamma) P_"nom" + Delta P_"gain", $
$ P_"min" = (1 - c)(1 - Gamma)(1 - r) P_"nom" - Delta P_"creep" - Delta P_"loss". $

Without a test Γ must be at least 0.25 for a lubricated bolt and 0.35 for a dry one.

*Torque and friction* (ECSS Eq. 6.3.12 to 6.3.15). The torque, less the prevailing torque, is divided by

$ d_2 / 2 (p / (pi d_2) + mu_"th" / (cos 30°)) + d_"uh" / 2 mu_"uh". $

The highest preload takes the highest torque with the lowest friction and prevailing torque, the lowest preload the opposite. The scatter Γ is not added, because the limits of friction already express it.

== Checks

$P_t$ and $P_s$ are the limit tension and shear, $"FF"$ the fitting factor and $"FS"$ the factor of safety of the check. No factor has a default value.

#show table: set math.equation(numbering: none)
#figure(
  data-table(columns: (auto, 1.35fr, auto), align: (left + horizon, left + horizon, left + horizon),
    table.header([*Check*], [*RF*], [*Source*]),
    [Separation], $ (P_"min" - F_"req") / ("FF" dot "FS" dot P_t) $, [NASA Eq. 19],
    [Slip], $ (mu P_"min") / ("FF" dot "FS" dot (P_s + mu P_t)) $, [NASA Eq. 86],
    [Yield of the bolt], $ "yield limit by Eq. 15–18" / ("FF" dot "FS" dot P_t) $, [NASA Eq. 15–18],
    [Crushing under the head], [tension at which the force in the bolt reaches $sigma_"br" A_"uh"$, over the acting tension], [ECSS Eq. 7.11.1–2],
    [Tightening], $ F_"ty" / sqrt(sigma^2 + 3 tau^2) $, [ECSS Eq. 6.5.1–7],
  ),
  caption: [Checks of preloaded bolts.],
)

- *Separation* does not use the relief $1 - n phi$. What is on the safe side for the force in the bolt would be on the unsafe side here.
- *Slip* takes the lowest friction of all contact surfaces. Without a test it may be at most 0.20 for clean bare metal and 0.10 otherwise. In symmetrical double shear one surface carries one half of the shear. Friction helps in no other check.
- *Crushing* examines both outer layers, with yield at the limit load and ultimate strength at the ultimate load.
- *Tightening* takes the worst of the four combinations of extreme thread friction and prevailing torque. The torsion uses the elastic modulus $pi d^3\/16$, which gives a stress one third higher than the plastic one in the example of the handbook. It needs a preload stated by torque.

The stress amplitude $n phi P_t \/ (2 A_t)$ is printed for information. Fatigue is not assessed.

*Example.* The M12 bolt of the _Worked Examples_: preload #val(m12, "joint_slip:F1.preload_min", unit: "N") to #val(m12, "joint_slip:F1.preload_max", unit: "N"), separation RF #rf(m12, "joint_separation:F1"), slip RF #rf(m12, "joint_slip:F1"), yield RF #rf(m12, "bolt_yield:F1").

= Verdict

Every check ends as passed, failed, not evaluated with the list of missing inputs, not applicable with a reason, or out of scope. The verdict of the joint follows from the required checks of all load sets:

- one failed check makes the joint fail, whatever is missing elsewhere;
- otherwise one check that was not evaluated makes the joint incomplete;
- the joint passes only when all required checks were evaluated and passed.

The lowest RF alone is therefore not the verdict. A joint with RF 2 in shear and no strength value for bearing is incomplete.

= Verification

The calculation is compared with worked examples of public documents, with hand calculations and with general properties. The tests run in SI and in imperial units.

#figure(
  data-table(columns: (1.2fr, 1.1fr, 1.1fr),
    table.header([*Case*], [*Reference*], [*Program*]),
    [ECSS 9.5.3, force from the moment], [4134 N and 1452 N], [the same within 1 N],
    [ECSS 9.5.2, net area], [1109 mm²], val("ecss_net_section", "net_section_tension:L1.net_area", unit: "mm²", digits: 1),
    [ECSS 9.5.2, margin], [5.07], [#val("ecss_net_section", "net_section_tension:L1.reserve_factor", digits: 2) − 1],
    [ECSS 7.14.1, preload], [4848 N to 12 129 N], [#val("ecss_preloaded_joint", "joint_slip:F1.preload_min") N to #val("ecss_preloaded_joint", "joint_slip:F1.preload_max") N],
    [ECSS 9.5.1, slip margin], [−0.04], [#val("ecss_preloaded_joint", "joint_slip:F1.reserve_factor", digits: 2) − 1, by the NASA equation],
    [Moment on a square group], [282.8 N], val("square_group_moment", "SW.f", digits: 1, unit: "N"),
    [Connectors 1 : 3], [2000 N and 6000 N], [#val("unequal_stiffness", "F1.fy") N and #val("unequal_stiffness", "F2.fy") N],
  ),
  caption: [Comparison with reference values.],
)

General properties under test: the sum of the forces equals the load; the order and names of the fasteners do not matter; rotating or moving the joint with its loads rotates the forces and keeps their size; a change of units keeps every RF; a double load halves RF where the check is linear; methods R0 and R1 agree for proportional weights.

Agreement with these cases shows that the equations are programmed correctly. Whether they describe your joint is a separate question, which is answered by the limits in this manual, by tests or by a detailed model.

#set heading(numbering: none)
= Symbols

#figure(
  data-table(columns: (auto, 1fr, auto, 1fr),
    table.header([*Symbol*], [*Meaning*], [*Symbol*], [*Meaning*]),
    $A_m$, [smallest area of the thread], $M_z$, [moment about z],
    $A_t$, [tensile stress area of the thread], $n phi$, [part of the outer load felt by the bolt],
    $a_l$, [shear-out length], $P$, [force, tension],
    $D$, [diameter of the fastener], $Q_i$, [force of fastener $i$ in the plane],
    $D_h$, [diameter of the hole], $r_i$, [distance from the heel line],
    $e$, [distance of the hole centre from the edge], [RF], [reserve factor],
    $F_"bru"$, [ultimate bearing strength], $t$, [thickness of the layer],
    $F_"su"$, [ultimate shear strength], $W$, [width of the layer; sum of weights],
    $F_"tu"$, [ultimate tensile strength], $w_i$, [weight of fastener $i$],
    $F_"ty"$, [tensile yield strength], $Gamma$, [scatter of the preload],
    $K_R$, [reduction factor of the net section], $mu$, [friction coefficient],
    $k_i$, [stiffness of connector $i$], $lambda$, [multiple of the load],
  ),
  caption: [Symbols.],
)

= Sources

#figure(
  data-table(columns: (1.4fr, 1fr),
    table.header([*Document*], [*Used for*]),
    [NASA-STD-5020B, _Requirements for Threaded Fastening Systems in Spaceflight Hardware_ (#link("https://standards.nasa.gov/standard/NASA/NASA-STD-5020")[standards.nasa.gov])], [shear, tension, their interaction, preload, separation, slip, yield],
    [ECSS-E-HB-32-23A Rev.1, _Threaded fasteners handbook_, 6 February 2023 (#link("https://ecss.nl/hbstms/ecss-e-hb-32-23a-rev-1-threaded-fasteners-handbook-6-february-2023/")[ecss.nl])], [bearing, shear-out, net section, preload by torque, crushing, tightening, worked examples],
    [NASA RP-1228, _Fastener Design Manual_, 1990 (#link("https://ntrs.nasa.gov/citations/19900009424")[ntrs.nasa.gov])], [distribution of an eccentric load, tension from a moment],
    [MIL-HDBK-5J, _Metallic Materials and Elements for Aerospace Vehicle Structures_, 31 January 2003 (#link("https://everyspec.com/MIL-HDBK/MIL-HDBK-0001-0099/MIL_HDBK_5J_139/")[everyspec.com])], [strength values of the supplied library, rules for bearing values; cancelled, superseded by MMPDS],
  ),
  caption: [Sources. All are public documents.],
)
