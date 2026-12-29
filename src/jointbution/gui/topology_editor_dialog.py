"""Localized modal editor for metal-joint topology.

The dialog owns a local draft only. Domain construction and plane
reconciliation stay in the Qt-free presenter. Widgets do not infer
material, kind, diameter, shank, thread, thread minor area or edge
distance from distribution data.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from jointbution.core import (
    NetSectionGeometry,
    NetSectionReductionSource,
    NetSectionTensionSource,
)
from jointbution.gui.presenter import (
    BLANK_ID,
    DUPLICATE_ID,
    EDGE_NORMAL_WITHOUT_DISTANCE,
    FASTENER_ID_MISMATCH,
    FASTENER_KIND_VALUES,
    INCOMPLETE_KIND,
    INCOMPLETE_MATERIAL,
    INCOMPLETE_MEMBER,
    INCOMPLETE_QUANTITY,
    INCOMPLETE_THREAD,
    INVALID_TOPOLOGY,
    MATERIAL_FAMILY_VALUES,
    NON_FINITE_VALUE,
    EditorSession,
    GuiError,
    TopologyEdgeRow,
    TopologyEditorState,
    TopologyFastenerRow,
    TopologyLayerRow,
    TopologyMemberRow,
    TopologyNetSectionRow,
    TopologyPlaneRow,
    TopologyThreadRow,
    blank_net_section_row,
    format_gui_number,
    next_numbered_id,
    parse_gui_optional_number,
    reconcile_topology_planes,
    topology_editor_state_from_document,
)

Translator = Callable[..., str]

_THREAD_SELECT = "select"
_THREAD_SHANK = "shank"
_THREAD_THREAD = "thread"

_NET_LAYER = 0
_NET_GEOMETRY = 1
_NET_WIDTH = 2
_NET_HOLES = 3
_NET_AREA = 4
_NET_DIRECTION = 5
_NET_TENSION_SOURCE = 6
_NET_FORCE = 7
_NET_REDUCTION_SOURCE = 8
_NET_FACTOR = 9

_ERROR_DETAIL_KEYS = {
    BLANK_ID: "gui.error.blank_id",
    DUPLICATE_ID: "gui.error.duplicate_id",
    FASTENER_ID_MISMATCH: "gui.error.fastener_id_mismatch",
    INCOMPLETE_KIND: "gui.error.incomplete_kind",
    INCOMPLETE_MATERIAL: "gui.error.incomplete_material",
    INCOMPLETE_MEMBER: "gui.error.incomplete_member",
    INCOMPLETE_QUANTITY: "gui.error.incomplete_quantity",
    INCOMPLETE_THREAD: "gui.error.incomplete_thread",
    INVALID_TOPOLOGY: "gui.error.invalid_topology",
    NON_FINITE_VALUE: "gui.error.non_finite_value",
    "THREADED_RIVET_FORBIDDEN": "gui.error.threaded_rivet_forbidden",
    "UNKNOWN_LAYER_MEMBER": "gui.error.unknown_layer_member",
    "INSUFFICIENT_STACK_LAYERS": "gui.error.invalid_topology",
    "INSUFFICIENT_MEMBERS": "gui.error.invalid_topology",
    "UNUSED_MEMBER": "gui.error.invalid_topology",
    "SHEAR_PLANE_STACK_MISMATCH": "gui.error.invalid_topology",
    "FASTENER_SHEAR_PLANE_MISMATCH": "gui.error.invalid_topology",
    "NON_POSITIVE_THICKNESS": "gui.error.incomplete_quantity",
    "NON_POSITIVE_DIAMETER": "gui.error.incomplete_quantity",
    "NON_POSITIVE_TEMPERATURE": "gui.error.invalid_topology",
    "INVALID_DESIGN_TEMPERATURE": "gui.error.invalid_topology",
    "INVALID_TEMPERATURE_DIMENSION": "gui.error.invalid_topology",
    "INVALID_THREAD_MINOR_AREA": "gui.error.invalid_thread_minor_area",
    "INVALID_THREAD_AREA_DIMENSION": "gui.error.invalid_thread_area_dimension",
    "NON_POSITIVE_THREAD_MINOR_AREA": "gui.error.non_positive_thread_minor_area",
    "THREAD_AREA_ON_RIVET": "gui.error.thread_area_on_rivet",
    "THREAD_AREA_NOT_BELOW_SHANK_AREA": "gui.error.thread_area_not_below_shank_area",
    "EDGE_DISTANCE_NOT_BEYOND_HOLE": "gui.error.edge_distance_not_beyond_hole",
    "UNKNOWN_EDGE_DISTANCE_LAYER": "gui.error.unknown_edge_distance_layer",
    "NON_POSITIVE_EDGE_DISTANCE": "gui.error.non_positive_edge_distance",
    "INVALID_EDGE_DISTANCE": "gui.error.invalid_edge_distance",
    "INVALID_EDGE_DISTANCE_DIMENSION": "gui.error.invalid_edge_distance_dimension",
    "DUPLICATE_EDGE_DISTANCE_LAYER": "gui.error.duplicate_edge_distance_layer",
    "INVALID_EDGE_DISTANCES": "gui.error.invalid_edge_distances",
    "INVALID_EDGE_NORMAL_ANGLE": "gui.error.invalid_edge_normal_angle",
    "INVALID_EDGE_NORMAL_ANGLE_DIMENSION": "gui.error.invalid_edge_normal_angle_dimension",
    EDGE_NORMAL_WITHOUT_DISTANCE: "gui.error.edge_normal_without_distance",
    "INVALID_NET_SECTION_GEOMETRY": "gui.error.invalid_net_section_geometry",
    "INVALID_NET_SECTION_TENSION_SOURCE": "gui.error.invalid_net_section_tension_source",
    "INVALID_NET_SECTION_REDUCTION_SOURCE": "gui.error.invalid_net_section_reduction_source",
    "MISSING_NET_SECTION_GROSS_WIDTH": "gui.error.missing_net_section_gross_width",
    "MISSING_NET_SECTION_HOLES_IN_ROW": "gui.error.missing_net_section_holes_in_row",
    "MISSING_NET_SECTION_NET_AREA": "gui.error.missing_net_section_net_area",
    "MISSING_NET_SECTION_TENSION_DIRECTION_ANGLE": (
        "gui.error.missing_net_section_tension_direction_angle"
    ),
    "MISSING_NET_SECTION_REDUCTION_FACTOR": "gui.error.missing_net_section_reduction_factor",
    "NET_SECTION_FIELD_NOT_APPLICABLE": "gui.error.net_section_field_not_applicable",
    "INVALID_NET_SECTION_WIDTH": "gui.error.invalid_net_section_width",
    "INVALID_NET_SECTION_WIDTH_DIMENSION": "gui.error.invalid_net_section_width_dimension",
    "INVALID_HOLES_IN_ROW": "gui.error.invalid_holes_in_row",
    "INVALID_NET_AREA": "gui.error.invalid_net_area",
    "INVALID_NET_AREA_DIMENSION": "gui.error.invalid_net_area_dimension",
    "INVALID_TENSION_DIRECTION_ANGLE": "gui.error.invalid_tension_direction_angle",
    "INVALID_TENSION_DIRECTION_ANGLE_DIMENSION": (
        "gui.error.invalid_tension_direction_angle_dimension"
    ),
    "INVALID_NET_SECTION_TENSION": "gui.error.invalid_net_section_tension",
    "INVALID_NET_SECTION_TENSION_DIMENSION": "gui.error.invalid_net_section_tension_dimension",
    "INVALID_REDUCTION_FACTOR": "gui.error.invalid_reduction_factor",
    "INVALID_NET_SECTIONS": "gui.error.invalid_net_sections",
    "DUPLICATE_NET_SECTION_LAYER": "gui.error.duplicate_net_section_layer",
    "UNKNOWN_NET_SECTION_LAYER": "gui.error.unknown_net_section_layer",
    "NET_SECTION_HOLES_EXCEED_WIDTH": "gui.error.net_section_holes_exceed_width",
    "NET_AREA_NOT_BELOW_GROSS": "gui.error.net_area_not_below_gross",
}


class TopologyEditorDialog(QDialog):
    """Resizable six-tab topology authoring dialog."""

    def __init__(
        self,
        session: EditorSession,
        translator: Translator,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._session = session
        self._tr = translator
        self._topology_present = session.document.assessment_input is not None
        initial = topology_editor_state_from_document(session.document)
        self._unmatched_ids = initial.unmatched_assessment_fastener_ids
        self._locale = QLocale(QLocale.Language.C)
        self._loading = False
        self._edge_originals: dict[tuple[str, str], float | None] = {}
        self._edge_angle_originals: dict[tuple[str, str], float | None] = {}
        # width, holes, area, direction, tension, K_R. Untouched text keeps these.
        self._net_originals: dict[
            str,
            tuple[float | None, int | None, float | None, float | None, float | None, float | None],
        ] = {}

        self.setObjectName("topology_editor_dialog")
        self.setModal(True)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(760, 560)
        self.resize(980, 680)
        self.setWindowTitle(self._tr("gui.dialog.topology_title"))

        self._tabs = QTabWidget(self)
        self._tabs.setObjectName("topology_tabs")

        self._members_tab = QWidget()
        self._members_tab.setObjectName("topology_members_tab")
        self._stack_tab = QWidget()
        self._stack_tab.setObjectName("topology_stack_tab")
        self._fasteners_tab = QWidget()
        self._fasteners_tab.setObjectName("topology_fasteners_tab")
        self._planes_tab = QWidget()
        self._planes_tab.setObjectName("topology_planes_tab")
        self._edges_tab = QWidget()
        self._edges_tab.setObjectName("topology_edges_tab")
        self._net_section_tab = QWidget()
        self._net_section_tab.setObjectName("topology_net_section_tab")

        self._members_table = self._make_table("topology_members_table", 6)
        self._stack_table = self._make_table("topology_stack_table", 3)
        self._fasteners_table = self._make_table("topology_fasteners_table", 9)
        self._planes_table = self._make_table("topology_planes_table", 5)
        self._planes_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._edge_table = self._make_table("topology_edge_table", 4)
        self._net_section_table = self._make_table("topology_net_section_table", 10)

        self._add_member_button = self._make_button(
            "topology_add_member_button",
            self._add_member,
        )
        self._remove_member_button = self._make_button(
            "topology_remove_member_button",
            self._remove_member,
        )
        self._add_layer_button = self._make_button(
            "topology_add_layer_button",
            self._add_layer,
        )
        self._remove_layer_button = self._make_button(
            "topology_remove_layer_button",
            self._remove_layer,
        )
        self._move_layer_up_button = self._make_button(
            "topology_move_layer_up_button",
            self._move_layer_up,
        )
        self._move_layer_down_button = self._make_button(
            "topology_move_layer_down_button",
            self._move_layer_down,
        )
        self._refresh_planes_button = self._make_button(
            "topology_refresh_planes_button",
            self._refresh_planes,
        )

        self._design_temperature_edit = QLineEdit(self)
        self._design_temperature_edit.setObjectName("topology_design_temperature_edit")
        self._design_temperature_edit.setLocale(self._locale)
        self._design_temperature_label = QLabel(self)
        self._interface_summary = QLabel(self)
        self._interface_summary.setObjectName("topology_interface_summary")
        self._interface_summary.setWordWrap(True)

        self._build_members_tab()
        self._build_stack_tab()
        self._build_fasteners_tab()
        self._build_planes_tab()
        self._build_edges_tab()
        self._build_net_section_tab()

        self._tabs.addTab(self._members_tab, "")
        self._tabs.addTab(self._stack_tab, "")
        self._tabs.addTab(self._fasteners_tab, "")
        self._tabs.addTab(self._planes_tab, "")
        self._tabs.addTab(self._edges_tab, "")
        self._tabs.addTab(self._net_section_tab, "")

        self._unmatched_warning = QLabel(self)
        self._unmatched_warning.setObjectName("topology_unmatched_warning")
        self._unmatched_warning.setWordWrap(True)
        self._error_label = QLabel(self)
        self._error_label.setObjectName("topology_error_label")
        self._error_label.setWordWrap(True)
        self._error_label.setVisible(False)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.setObjectName("topology_button_box")
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if ok_button is None or cancel_button is None:
            raise RuntimeError("QDialogButtonBox did not create OK/Cancel buttons.")
        self._ok_button = ok_button
        self._cancel_button = cancel_button
        self._ok_button.setObjectName("topology_ok_button")
        self._cancel_button.setObjectName("topology_cancel_button")
        self._ok_button.setDefault(True)
        self._remove_button = buttons.addButton(
            "",
            QDialogButtonBox.ButtonRole.DestructiveRole,
        )
        if self._remove_button is None:
            raise RuntimeError("QDialogButtonBox did not create Remove topology.")
        self._remove_button.setObjectName("topology_remove_button")
        self._remove_button.setEnabled(self._topology_present)
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)
        self._remove_button.clicked.connect(self._on_remove_topology)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(self._unmatched_warning)
        layout.addWidget(self._tabs, 1)
        layout.addWidget(self._error_label)
        layout.addWidget(buttons)

        self._retranslate()
        self._load_state(initial)
        self._tabs.currentChanged.connect(self._on_tab_changed)

    def _make_table(self, object_name: str, columns: int) -> QTableWidget:
        table = QTableWidget(0, columns)
        table.setObjectName(object_name)
        table.setLocale(self._locale)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        return table

    def _make_button(self, object_name: str, handler: Callable[[], None]) -> QPushButton:
        button = QPushButton()
        button.setObjectName(object_name)
        button.clicked.connect(handler)
        return button

    def _button_row(self, *buttons: QPushButton) -> QHBoxLayout:
        row = QHBoxLayout()
        for button in buttons:
            row.addWidget(button)
        row.addStretch(1)
        return row

    def _build_members_tab(self) -> None:
        layout = QVBoxLayout(self._members_tab)
        layout.addLayout(
            self._button_row(self._add_member_button, self._remove_member_button)
        )
        layout.addWidget(self._members_table)

    def _build_stack_tab(self) -> None:
        layout = QVBoxLayout(self._stack_tab)
        layout.addLayout(
            self._button_row(
                self._add_layer_button,
                self._remove_layer_button,
                self._move_layer_up_button,
                self._move_layer_down_button,
                self._refresh_planes_button,
            )
        )
        form = QFormLayout()
        form.addRow(self._design_temperature_label, self._design_temperature_edit)
        layout.addLayout(form)
        layout.addWidget(self._interface_summary)
        layout.addWidget(self._stack_table)

    def _build_fasteners_tab(self) -> None:
        layout = QVBoxLayout(self._fasteners_tab)
        layout.addWidget(self._fasteners_table)

    def _build_planes_tab(self) -> None:
        layout = QVBoxLayout(self._planes_tab)
        layout.addWidget(self._planes_table)

    def _build_edges_tab(self) -> None:
        layout = QVBoxLayout(self._edges_tab)
        layout.addWidget(self._edge_table)

    def _build_net_section_tab(self) -> None:
        layout = QVBoxLayout(self._net_section_tab)
        layout.addWidget(self._net_section_table)

    def _retranslate(self) -> None:
        self.setWindowTitle(self._tr("gui.dialog.topology_title"))
        self._tabs.setTabText(0, self._tr("gui.topology.tab.members"))
        self._tabs.setTabText(1, self._tr("gui.topology.tab.stack"))
        self._tabs.setTabText(2, self._tr("gui.topology.tab.fasteners"))
        self._tabs.setTabText(3, self._tr("gui.topology.tab.planes"))
        self._tabs.setTabText(4, self._tr("gui.topology.tab.edges"))
        self._tabs.setTabText(5, self._tr("gui.topology.tab.net_section"))
        self._add_member_button.setText(self._tr("gui.button.add"))
        self._remove_member_button.setText(self._tr("gui.button.remove"))
        self._add_layer_button.setText(self._tr("gui.button.add"))
        self._remove_layer_button.setText(self._tr("gui.button.remove"))
        self._move_layer_up_button.setText(self._tr("gui.button.move_up"))
        self._move_layer_down_button.setText(self._tr("gui.button.move_down"))
        self._refresh_planes_button.setText(self._tr("gui.button.refresh_shear_planes"))
        self._design_temperature_label.setText(
            self._tr("gui.topology.label.design_temperature")
        )
        self._ok_button.setText(self._tr("gui.button.ok"))
        self._cancel_button.setText(self._tr("gui.button.cancel"))
        self._remove_button.setText(self._tr("gui.button.remove_topology"))
        self._set_headers(
            self._members_table,
            (
                "gui.column.id",
                "gui.topology.column.material_family",
                "gui.topology.column.designation",
                "gui.topology.column.product_form",
                "gui.topology.column.condition",
                "gui.topology.column.direction",
            ),
        )
        self._set_headers(
            self._stack_table,
            (
                "gui.topology.column.layer_id",
                "gui.topology.column.member_id",
                "gui.topology.column.thickness_mm",
            ),
        )
        self._set_headers(
            self._fasteners_table,
            (
                "gui.topology.column.fastener_id",
                "gui.topology.column.kind",
                "gui.topology.column.material_family",
                "gui.topology.column.designation",
                "gui.topology.column.product_form",
                "gui.topology.column.condition",
                "gui.topology.column.direction",
                "gui.topology.column.diameter_mm",
                "gui.topology.column.thread_minor_area_mm2",
            ),
        )
        area_header = self._fasteners_table.horizontalHeaderItem(8)
        if area_header is not None:
            area_header.setToolTip(
                self._tr("gui.topology.column.thread_minor_area_tooltip")
            )
        self._set_headers(
            self._planes_table,
            (
                "gui.topology.column.fastener_id",
                "gui.topology.column.shear_plane_id",
                "gui.topology.column.first_layer_id",
                "gui.topology.column.second_layer_id",
                "gui.topology.column.thread_location",
            ),
        )
        self._set_headers(
            self._edge_table,
            (
                "gui.topology.column.fastener_id",
                "gui.topology.column.layer_id",
                "gui.topology.column.edge_distance_mm",
                "gui.topology.column.edge_normal_deg",
            ),
        )
        self._apply_edge_tooltips()
        self._set_headers(
            self._net_section_table,
            (
                "gui.topology.column.layer_id",
                "gui.topology.column.net_section_geometry",
                "gui.topology.column.gross_width_mm",
                "gui.topology.column.holes_in_row",
                "gui.topology.column.net_area_mm2",
                "gui.topology.column.tension_direction_deg",
                "gui.topology.column.tension_source",
                "gui.topology.column.tension_load_n",
                "gui.topology.column.reduction_source",
                "gui.topology.column.reduction_factor",
            ),
        )
        self._apply_net_section_header_tooltips()
        if self._unmatched_ids:
            self._unmatched_warning.setText(
                self._tr(
                    "gui.topology.unmatched_warning",
                    ids=", ".join(self._unmatched_ids),
                )
            )
            self._unmatched_warning.setVisible(True)
        else:
            self._unmatched_warning.setText("")
            self._unmatched_warning.setVisible(False)

    def _set_headers(self, table: QTableWidget, keys: tuple[str, ...]) -> None:
        for index, key in enumerate(keys):
            table.setHorizontalHeaderItem(index, QTableWidgetItem(self._tr(key)))

    def _load_state(self, state: TopologyEditorState) -> None:
        self._loading = True
        self._load_members(state.members)
        self._load_layers(state.stack_layers)
        if state.design_temperature_c is None:
            self._design_temperature_edit.setText("")
        else:
            self._design_temperature_edit.setText(
                format_gui_number(state.design_temperature_c)
            )
        self._load_fasteners(state.fasteners)
        self._load_planes(state.shear_planes, state.thread_locations)
        self._load_edges(state.edges)
        self._load_net_sections(state.net_sections)
        self._loading = False
        self._update_interface_summary()

    def _load_members(self, rows: Sequence[TopologyMemberRow]) -> None:
        self._members_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            self._set_text_item(self._members_table, index, 0, row.member_id)
            self._set_enum_combo(
                self._members_table,
                index,
                1,
                f"topology_member_family_combo_{index}",
                MATERIAL_FAMILY_VALUES,
                "gui.enum.material_family.",
                row.material_family,
            )
            self._set_text_item(self._members_table, index, 2, row.material_designation)
            self._set_text_item(self._members_table, index, 3, row.product_form)
            self._set_text_item(self._members_table, index, 4, row.condition)
            self._set_text_item(self._members_table, index, 5, row.direction)

    def _load_layers(self, rows: Sequence[TopologyLayerRow]) -> None:
        member_ids = self._current_member_ids()
        self._stack_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            self._set_text_item(self._stack_table, index, 0, row.layer_id)
            self._set_member_combo(index, member_ids, row.member_id)
            self._set_optional_number_item(self._stack_table, index, 2, row.thickness_mm)

    def _load_fasteners(self, rows: Sequence[TopologyFastenerRow]) -> None:
        self._fasteners_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            self._set_text_item(
                self._fasteners_table,
                index,
                0,
                row.fastener_id,
                editable=False,
            )
            self._set_enum_combo(
                self._fasteners_table,
                index,
                1,
                f"topology_fastener_kind_combo_{index}",
                FASTENER_KIND_VALUES,
                "gui.enum.fastener_kind.",
                row.kind,
            )
            self._set_enum_combo(
                self._fasteners_table,
                index,
                2,
                f"topology_fastener_family_combo_{index}",
                MATERIAL_FAMILY_VALUES,
                "gui.enum.material_family.",
                row.material_family,
            )
            self._set_text_item(self._fasteners_table, index, 3, row.material_designation)
            self._set_text_item(self._fasteners_table, index, 4, row.product_form)
            self._set_text_item(self._fasteners_table, index, 5, row.condition)
            self._set_text_item(self._fasteners_table, index, 6, row.direction)
            self._set_optional_number_item(self._fasteners_table, index, 7, row.diameter_mm)
            self._set_optional_number_item(
                self._fasteners_table,
                index,
                8,
                row.thread_minor_area_mm2,
            )

    def _load_planes(
        self,
        planes: Sequence[TopologyPlaneRow],
        threads: Sequence[TopologyThreadRow],
    ) -> None:
        thread_map = {
            (row.fastener_id, row.shear_plane_id): row.thread_in_shear_plane
            for row in threads
        }
        pairs = [
            (fastener_id, plane)
            for fastener_id in self._current_fastener_ids()
            for plane in planes
        ]
        self._planes_table.setRowCount(len(pairs))
        for index, (fastener_id, plane) in enumerate(pairs):
            self._set_text_item(
                self._planes_table, index, 0, fastener_id, editable=False
            )
            self._set_text_item(
                self._planes_table, index, 1, plane.shear_plane_id, editable=False
            )
            self._set_text_item(
                self._planes_table, index, 2, plane.first_layer_id, editable=False
            )
            self._set_text_item(
                self._planes_table, index, 3, plane.second_layer_id, editable=False
            )
            self._set_thread_combo(
                index,
                thread_map.get((fastener_id, plane.shear_plane_id)),
            )

    def _edge_tooltip(self) -> str:
        return self._tr("gui.topology.column.edge_distance_tooltip")

    def _edge_normal_tooltip(self) -> str:
        return self._tr("gui.topology.column.edge_normal_tooltip")

    def _apply_edge_tooltips(self) -> None:
        distance_tooltip = self._edge_tooltip()
        normal_tooltip = self._edge_normal_tooltip()
        distance_header = self._edge_table.horizontalHeaderItem(2)
        if distance_header is not None:
            distance_header.setToolTip(distance_tooltip)
        normal_header = self._edge_table.horizontalHeaderItem(3)
        if normal_header is not None:
            normal_header.setToolTip(normal_tooltip)
        for row in range(self._edge_table.rowCount()):
            for column in range(3):
                item = self._edge_table.item(row, column)
                if item is not None:
                    item.setToolTip(distance_tooltip)
            normal_item = self._edge_table.item(row, 3)
            if normal_item is not None:
                normal_item.setToolTip(normal_tooltip)

    def _load_edges(self, rows: Sequence[TopologyEdgeRow]) -> None:
        self._edge_table.setRowCount(len(rows))
        originals: dict[tuple[str, str], float | None] = {}
        angle_originals: dict[tuple[str, str], float | None] = {}
        for index, row in enumerate(rows):
            key = (row.fastener_id, row.layer_id)
            originals[key] = row.edge_distance_mm
            angle_originals[key] = row.edge_normal_deg
            self._set_text_item(
                self._edge_table,
                index,
                0,
                row.fastener_id,
                editable=False,
            )
            self._set_text_item(
                self._edge_table,
                index,
                1,
                row.layer_id,
                editable=False,
            )
            self._set_optional_number_item(
                self._edge_table,
                index,
                2,
                row.edge_distance_mm,
            )
            self._set_optional_number_item(
                self._edge_table,
                index,
                3,
                row.edge_normal_deg,
            )
        self._edge_originals = originals
        self._edge_angle_originals = angle_originals
        self._apply_edge_tooltips()

    def _current_layer_ids(self) -> list[str]:
        return [
            self._cell_text(self._stack_table, index, 0)
            for index in range(self._stack_table.rowCount())
        ]

    def _read_preserved_edge_number(
        self,
        row: int,
        column: int,
        originals: dict[tuple[str, str], float | None],
        field: str,
    ) -> float | None:
        fastener_id = self._cell_text(self._edge_table, row, 0)
        layer_id = self._cell_text(self._edge_table, row, 1)
        text = self._cell_text(self._edge_table, row, column)
        original = originals.get((fastener_id, layer_id))
        # The displayed text is a rounded view of the stored float. Keeping
        # that float when the cell is untouched lets an inch distance or a
        # radian angle survive as the same Quantity.
        if text.strip() == "":
            return None
        if original is not None and text.strip() == format_gui_number(original):
            return original
        return parse_gui_optional_number(text, field)

    def _read_edge_value(self, row: int) -> float | None:
        return self._read_preserved_edge_number(
            row,
            2,
            self._edge_originals,
            "edge_distance",
        )

    def _read_edge_angle(self, row: int) -> float | None:
        return self._read_preserved_edge_number(
            row,
            3,
            self._edge_angle_originals,
            "edge_normal_angle",
        )

    def _sync_edges_or_show_error(self) -> None:
        try:
            self._sync_edge_table()
        except GuiError as exc:
            self._show_error(exc)
            return
        self._clear_error()

    def _sync_edge_table(self) -> None:
        if self._loading:
            return
        current: dict[tuple[str, str], tuple[float | None, float | None]] = {}
        for index in range(self._edge_table.rowCount()):
            key = (
                self._cell_text(self._edge_table, index, 0),
                self._cell_text(self._edge_table, index, 1),
            )
            current[key] = (self._read_edge_value(index), self._read_edge_angle(index))
        pairs = [
            (fastener_id, layer_id)
            for fastener_id in self._current_fastener_ids()
            for layer_id in self._current_layer_ids()
        ]
        rows = tuple(
            TopologyEdgeRow(
                fastener_id=fastener_id,
                layer_id=layer_id,
                edge_distance_mm=current.get((fastener_id, layer_id), (None, None))[0],
                edge_normal_deg=current.get((fastener_id, layer_id), (None, None))[1],
            )
            for fastener_id, layer_id in pairs
        )
        self._load_edges(rows)

    def _collect_edges(self) -> tuple[TopologyEdgeRow, ...]:
        rows: list[TopologyEdgeRow] = []
        for index in range(self._edge_table.rowCount()):
            rows.append(
                TopologyEdgeRow(
                    fastener_id=self._cell_text(self._edge_table, index, 0),
                    layer_id=self._cell_text(self._edge_table, index, 1),
                    edge_distance_mm=self._read_edge_value(index),
                    edge_normal_deg=self._read_edge_angle(index),
                )
            )
        return tuple(rows)

    def _set_text_item(
        self,
        table: QTableWidget,
        row: int,
        column: int,
        text: str,
        *,
        editable: bool = True,
    ) -> None:
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if not editable:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        table.setItem(row, column, item)

    def _set_optional_number_item(
        self,
        table: QTableWidget,
        row: int,
        column: int,
        value: float | None,
    ) -> None:
        text = "" if value is None else format_gui_number(value)
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        table.setItem(row, column, item)

    def _set_enum_combo(
        self,
        table: QTableWidget,
        row: int,
        column: int,
        object_name: str,
        values: Sequence[object],
        key_prefix: str,
        selected: object | None,
    ) -> None:
        combo = QComboBox(table)
        combo.setObjectName(object_name)
        combo.setEditable(False)
        combo.addItem(self._tr("gui.combo.select"), None)
        for value in values:
            enum_value = getattr(value, "value", value)
            combo.addItem(self._tr(f"{key_prefix}{enum_value}"), value)
        index = combo.findData(selected)
        combo.setCurrentIndex(index if index >= 0 else 0)
        table.setCellWidget(row, column, combo)

    def _set_member_combo(
        self,
        row: int,
        member_ids: Sequence[str],
        selected: str,
    ) -> None:
        combo = QComboBox(self._stack_table)
        combo.setObjectName(f"topology_layer_member_combo_{row}")
        combo.setEditable(False)
        combo.addItem(self._tr("gui.combo.select"), "")
        for member_id in member_ids:
            combo.addItem(member_id, member_id)
        if selected != "" and selected not in member_ids:
            combo.addItem(selected, selected)
        index = combo.findData(selected)
        combo.setCurrentIndex(index if index >= 0 else 0)
        self._stack_table.setCellWidget(row, 1, combo)

    def _set_thread_combo(self, row: int, selected: bool | None) -> None:
        combo = QComboBox(self._planes_table)
        combo.setObjectName(f"topology_thread_combo_{row}")
        combo.setEditable(False)
        combo.addItem(self._tr("gui.combo.select"), _THREAD_SELECT)
        combo.addItem(self._tr("gui.combo.shank"), _THREAD_SHANK)
        combo.addItem(self._tr("gui.combo.thread"), _THREAD_THREAD)
        if selected is True:
            combo.setCurrentIndex(combo.findData(_THREAD_THREAD))
        elif selected is False:
            combo.setCurrentIndex(combo.findData(_THREAD_SHANK))
        else:
            combo.setCurrentIndex(0)
        self._planes_table.setCellWidget(row, 4, combo)

    def _cell_text(self, table: QTableWidget, row: int, column: int) -> str:
        item = table.item(row, column)
        if item is None:
            return ""
        return item.text()

    def _combo(self, table: QTableWidget, row: int, column: int) -> QComboBox | None:
        widget = table.cellWidget(row, column)
        if isinstance(widget, QComboBox):
            return widget
        return None

    def _combo_data(self, table: QTableWidget, row: int, column: int) -> object:
        combo = self._combo(table, row, column)
        if combo is None:
            return None
        return combo.currentData()

    def _current_member_ids(self) -> tuple[str, ...]:
        return tuple(
            self._cell_text(self._members_table, index, 0)
            for index in range(self._members_table.rowCount())
        )

    def _current_fastener_ids(self) -> tuple[str, ...]:
        return tuple(
            self._cell_text(self._fasteners_table, index, 0)
            for index in range(self._fasteners_table.rowCount())
        )

    def _enum_or_none[E](self, data: object, allowed: Sequence[E]) -> E | None:
        for item in allowed:
            if data is item or data == item or data == getattr(item, "value", None):
                return item
        return None

    def _thread_from_combo(self, data: object) -> bool | None:
        if data == _THREAD_SHANK:
            return False
        if data == _THREAD_THREAD:
            return True
        return None

    def _collect_members(self) -> tuple[TopologyMemberRow, ...]:
        rows: list[TopologyMemberRow] = []
        for index in range(self._members_table.rowCount()):
            family = self._enum_or_none(
                self._combo_data(self._members_table, index, 1),
                MATERIAL_FAMILY_VALUES,
            )
            rows.append(
                TopologyMemberRow(
                    member_id=self._cell_text(self._members_table, index, 0),
                    material_family=family,
                    material_designation=self._cell_text(self._members_table, index, 2),
                    product_form=self._cell_text(self._members_table, index, 3),
                    condition=self._cell_text(self._members_table, index, 4),
                    direction=self._cell_text(self._members_table, index, 5),
                )
            )
        return tuple(rows)

    def _collect_layers(self) -> tuple[TopologyLayerRow, ...]:
        rows: list[TopologyLayerRow] = []
        for index in range(self._stack_table.rowCount()):
            member_data = self._combo_data(self._stack_table, index, 1)
            member_id = member_data if isinstance(member_data, str) else ""
            rows.append(
                TopologyLayerRow(
                    layer_id=self._cell_text(self._stack_table, index, 0),
                    member_id=member_id,
                    thickness_mm=parse_gui_optional_number(
                        self._cell_text(self._stack_table, index, 2),
                        "thickness",
                    ),
                )
            )
        return tuple(rows)

    def _collect_fasteners(self) -> tuple[TopologyFastenerRow, ...]:
        rows: list[TopologyFastenerRow] = []
        for index in range(self._fasteners_table.rowCount()):
            kind = self._enum_or_none(
                self._combo_data(self._fasteners_table, index, 1),
                FASTENER_KIND_VALUES,
            )
            family = self._enum_or_none(
                self._combo_data(self._fasteners_table, index, 2),
                MATERIAL_FAMILY_VALUES,
            )
            rows.append(
                TopologyFastenerRow(
                    fastener_id=self._cell_text(self._fasteners_table, index, 0),
                    kind=kind,
                    material_family=family,
                    material_designation=self._cell_text(self._fasteners_table, index, 3),
                    product_form=self._cell_text(self._fasteners_table, index, 4),
                    condition=self._cell_text(self._fasteners_table, index, 5),
                    direction=self._cell_text(self._fasteners_table, index, 6),
                    diameter_mm=parse_gui_optional_number(
                        self._cell_text(self._fasteners_table, index, 7),
                        "diameter",
                    ),
                    thread_minor_area_mm2=parse_gui_optional_number(
                        self._cell_text(self._fasteners_table, index, 8),
                        "thread_minor_area",
                    ),
                )
            )
        return tuple(rows)

    def _collect_planes(self) -> tuple[TopologyPlaneRow, ...]:
        planes: list[TopologyPlaneRow] = []
        seen: set[str] = set()
        for index in range(self._planes_table.rowCount()):
            plane_id = self._cell_text(self._planes_table, index, 1)
            if plane_id in seen:
                continue
            seen.add(plane_id)
            planes.append(
                TopologyPlaneRow(
                    shear_plane_id=plane_id,
                    first_layer_id=self._cell_text(self._planes_table, index, 2),
                    second_layer_id=self._cell_text(self._planes_table, index, 3),
                )
            )
        return tuple(planes)

    def _collect_threads(self) -> tuple[TopologyThreadRow, ...]:
        rows: list[TopologyThreadRow] = []
        for index in range(self._planes_table.rowCount()):
            rows.append(
                TopologyThreadRow(
                    fastener_id=self._cell_text(self._planes_table, index, 0),
                    shear_plane_id=self._cell_text(self._planes_table, index, 1),
                    thread_in_shear_plane=self._thread_from_combo(
                        self._combo_data(self._planes_table, index, 4)
                    ),
                )
            )
        return tuple(rows)

    def _apply_net_section_header_tooltips(self) -> None:
        tips = {
            _NET_GEOMETRY: "gui.topology.column.net_section_geometry_tooltip",
            _NET_WIDTH: "gui.topology.column.gross_width_tooltip",
            _NET_HOLES: "gui.topology.column.holes_in_row_tooltip",
            _NET_AREA: "gui.topology.column.net_area_tooltip",
            _NET_DIRECTION: "gui.topology.column.tension_direction_tooltip",
            _NET_TENSION_SOURCE: "gui.topology.column.tension_source_tooltip",
            _NET_FORCE: "gui.topology.column.tension_load_tooltip",
            _NET_REDUCTION_SOURCE: "gui.topology.column.reduction_source_tooltip",
            _NET_FACTOR: "gui.topology.column.reduction_factor_tooltip",
        }
        for column, key in tips.items():
            header = self._net_section_table.horizontalHeaderItem(column)
            if header is not None:
                header.setToolTip(self._tr(key))

    def _apply_net_section_cell_tooltips(self) -> None:
        tips = {
            _NET_GEOMETRY: "gui.topology.column.net_section_geometry_tooltip",
            _NET_WIDTH: "gui.topology.column.gross_width_tooltip",
            _NET_HOLES: "gui.topology.column.holes_in_row_tooltip",
            _NET_AREA: "gui.topology.column.net_area_tooltip",
            _NET_DIRECTION: "gui.topology.column.tension_direction_tooltip",
            _NET_TENSION_SOURCE: "gui.topology.column.tension_source_tooltip",
            _NET_FORCE: "gui.topology.column.tension_load_tooltip",
            _NET_REDUCTION_SOURCE: "gui.topology.column.reduction_source_tooltip",
            _NET_FACTOR: "gui.topology.column.reduction_factor_tooltip",
        }
        for row in range(self._net_section_table.rowCount()):
            for column, key in tips.items():
                item = self._net_section_table.item(row, column)
                if item is not None:
                    item.setToolTip(self._tr(key))
                combo = self._combo(self._net_section_table, row, column)
                if combo is not None:
                    combo.setToolTip(self._tr(key))

    def _set_net_choice_combo(
        self,
        row: int,
        column: int,
        object_name: str,
        values: Sequence[object],
        key_prefix: str,
        selected: object | None,
        *,
        blank_key: str | None,
    ) -> None:
        combo = QComboBox(self._net_section_table)
        combo.setObjectName(object_name)
        combo.setEditable(False)
        if blank_key is not None:
            combo.addItem(self._tr(blank_key), None)
        for value in values:
            enum_value = getattr(value, "value", value)
            combo.addItem(self._tr(f"{key_prefix}{enum_value}"), value)
        index = combo.findData(selected)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.currentIndexChanged.connect(
            lambda _index, row_index=row: self._on_net_section_choice_changed(row_index)
        )
        # setCellWidget does not delete the widget it replaces. A reload
        # would otherwise leave a second combo with the same object name,
        # and findChild would return the stale one.
        previous = self._net_section_table.cellWidget(row, column)
        self._net_section_table.setCellWidget(row, column, combo)
        if previous is not None and previous is not combo:
            previous.setObjectName("")
            previous.hide()
            previous.deleteLater()

    def _set_numeric_enabled(self, row: int, column: int, enabled: bool, *, clear: bool) -> None:
        item = self._net_section_table.item(row, column)
        if item is None:
            return
        flags = item.flags()
        if enabled:
            item.setFlags(flags | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable)
            return
        item.setFlags(flags & ~Qt.ItemFlag.ItemIsEnabled & ~Qt.ItemFlag.ItemIsEditable)
        if clear:
            item.setText("")

    def _net_geometry(self, row: int) -> NetSectionGeometry | None:
        return self._enum_or_none(
            self._combo_data(self._net_section_table, row, _NET_GEOMETRY),
            tuple(NetSectionGeometry),
        )

    def _net_tension_source(self, row: int) -> NetSectionTensionSource:
        selected = self._enum_or_none(
            self._combo_data(self._net_section_table, row, _NET_TENSION_SOURCE),
            tuple(NetSectionTensionSource),
        )
        if selected is None:
            return NetSectionTensionSource.FASTENER_LOAD_SUM
        return selected

    def _net_reduction_source(self, row: int) -> NetSectionReductionSource:
        selected = self._enum_or_none(
            self._combo_data(self._net_section_table, row, _NET_REDUCTION_SOURCE),
            tuple(NetSectionReductionSource),
        )
        if selected is None:
            return NetSectionReductionSource.ECSS_CURVE_1
        return selected

    def _apply_net_section_row_rules(self, row: int, *, clear_forbidden: bool) -> None:
        geometry = self._net_geometry(row)
        has_geometry = geometry is not None
        straight = geometry is NetSectionGeometry.STRAIGHT_ROW
        staggered = geometry is NetSectionGeometry.STAGGERED_PATHS
        authored_area = geometry is NetSectionGeometry.AUTHORED_NET_AREA
        self._set_numeric_enabled(
            row,
            _NET_WIDTH,
            straight or staggered or authored_area,
            clear=clear_forbidden,
        )
        self._set_numeric_enabled(row, _NET_HOLES, straight, clear=clear_forbidden)
        self._set_numeric_enabled(row, _NET_AREA, authored_area, clear=clear_forbidden)
        self._set_numeric_enabled(row, _NET_DIRECTION, staggered, clear=clear_forbidden)
        self._set_numeric_enabled(
            row,
            _NET_FORCE,
            has_geometry and self._net_tension_source(row) is NetSectionTensionSource.AUTHORED,
            clear=clear_forbidden,
        )
        self._set_numeric_enabled(
            row,
            _NET_FACTOR,
            (
                has_geometry
                and self._net_reduction_source(row) is NetSectionReductionSource.AUTHORED
            ),
            clear=clear_forbidden,
        )

    def _on_net_section_choice_changed(self, row: int) -> None:
        if self._loading:
            return
        self._apply_net_section_row_rules(row, clear_forbidden=True)

    def _paint_net_section_row(self, index: int, row: TopologyNetSectionRow) -> None:
        self._set_text_item(
            self._net_section_table,
            index,
            _NET_LAYER,
            row.layer_id,
            editable=False,
        )
        self._set_net_choice_combo(
            index,
            _NET_GEOMETRY,
            f"topology_net_section_geometry_combo_{index}",
            tuple(NetSectionGeometry),
            "gui.enum.net_section_geometry.",
            row.geometry,
            blank_key="gui.topology.net_section.geometry.none",
        )
        self._set_optional_number_item(
            self._net_section_table,
            index,
            _NET_WIDTH,
            row.gross_width_mm,
        )
        self._set_optional_number_item(
            self._net_section_table,
            index,
            _NET_HOLES,
            None if row.holes_in_row is None else float(row.holes_in_row),
        )
        holes_item = self._net_section_table.item(index, _NET_HOLES)
        if holes_item is not None and row.holes_in_row is not None:
            holes_item.setText(str(row.holes_in_row))
        self._set_optional_number_item(
            self._net_section_table,
            index,
            _NET_AREA,
            row.net_area_mm2,
        )
        self._set_optional_number_item(
            self._net_section_table,
            index,
            _NET_DIRECTION,
            row.tension_direction_deg,
        )
        self._set_net_choice_combo(
            index,
            _NET_TENSION_SOURCE,
            f"topology_net_section_tension_source_combo_{index}",
            tuple(NetSectionTensionSource),
            "gui.enum.net_section_tension_source.",
            row.tension_source,
            blank_key=None,
        )
        self._set_optional_number_item(
            self._net_section_table,
            index,
            _NET_FORCE,
            row.tension_load_n,
        )
        self._set_net_choice_combo(
            index,
            _NET_REDUCTION_SOURCE,
            f"topology_net_section_reduction_source_combo_{index}",
            tuple(NetSectionReductionSource),
            "gui.enum.net_section_reduction_source.",
            row.reduction_source,
            blank_key=None,
        )
        self._set_optional_number_item(
            self._net_section_table,
            index,
            _NET_FACTOR,
            row.reduction_factor,
        )
        self._net_originals[row.layer_id] = (
            row.gross_width_mm,
            row.holes_in_row,
            row.net_area_mm2,
            row.tension_direction_deg,
            row.tension_load_n,
            row.reduction_factor,
        )
        self._apply_net_section_row_rules(index, clear_forbidden=False)

    def _load_net_sections(self, rows: Sequence[TopologyNetSectionRow]) -> None:
        previous_loading = self._loading
        self._loading = True
        self._net_section_table.setRowCount(len(rows))
        self._net_originals = {}
        for index, row in enumerate(rows):
            self._paint_net_section_row(index, row)
        self._loading = previous_loading
        self._apply_net_section_cell_tooltips()

    def _cell_is_enabled(self, table: QTableWidget, row: int, column: int) -> bool:
        item = table.item(row, column)
        if item is None:
            return False
        return bool(item.flags() & Qt.ItemFlag.ItemIsEnabled)

    def _read_preserved_float(
        self,
        row: int,
        column: int,
        original: float | None,
        field: str,
    ) -> float | None:
        if not self._cell_is_enabled(self._net_section_table, row, column):
            return None
        text = self._cell_text(self._net_section_table, row, column)
        if text.strip() == "":
            return None
        if original is not None and text.strip() == format_gui_number(original):
            return original
        return parse_gui_optional_number(text, field)

    def _read_holes(self, row: int, original: int | None) -> int | None:
        if not self._cell_is_enabled(self._net_section_table, row, _NET_HOLES):
            return None
        text = self._cell_text(self._net_section_table, row, _NET_HOLES).strip()
        if text == "":
            return None
        if original is not None and text == str(original):
            return original
        body = text[1:] if text.startswith("+") else text
        if body.isdigit() and int(body) >= 1:
            return int(body)
        raise GuiError(
            "INVALID_HOLES_IN_ROW",
            "holes_in_row must be an integer greater than or equal to 1.",
        )

    def _read_net_section_row(self, index: int) -> TopologyNetSectionRow:
        layer_id = self._cell_text(self._net_section_table, index, _NET_LAYER)
        original = self._net_originals.get(layer_id)
        if original is None:
            width_original = None
            holes_original = None
            area_original = None
            direction_original = None
            tension_original = None
            factor_original = None
        else:
            (
                width_original,
                holes_original,
                area_original,
                direction_original,
                tension_original,
                factor_original,
            ) = original
        return TopologyNetSectionRow(
            layer_id=layer_id,
            geometry=self._net_geometry(index),
            gross_width_mm=self._read_preserved_float(
                index,
                _NET_WIDTH,
                width_original,
                "gross_width",
            ),
            holes_in_row=self._read_holes(index, holes_original),
            net_area_mm2=self._read_preserved_float(
                index,
                _NET_AREA,
                area_original,
                "net_area",
            ),
            tension_direction_deg=self._read_preserved_float(
                index,
                _NET_DIRECTION,
                direction_original,
                "tension_direction_angle",
            ),
            tension_source=self._net_tension_source(index),
            tension_load_n=self._read_preserved_float(
                index,
                _NET_FORCE,
                tension_original,
                "tension_load",
            ),
            reduction_source=self._net_reduction_source(index),
            reduction_factor=self._read_preserved_float(
                index,
                _NET_FACTOR,
                factor_original,
                "reduction_factor",
            ),
        )

    def _sync_net_sections_or_show_error(self) -> None:
        try:
            self._sync_net_section_table()
        except GuiError as exc:
            self._show_error(exc)
            return
        self._clear_error()

    def _sync_net_section_table(self) -> None:
        if self._loading:
            return
        current = {
            self._read_net_section_row(index).layer_id: self._read_net_section_row(index)
            for index in range(self._net_section_table.rowCount())
        }
        rows = tuple(
            current.get(layer_id, blank_net_section_row(layer_id))
            for layer_id in self._current_layer_ids()
        )
        self._load_net_sections(rows)

    def _collect_net_sections(self) -> tuple[TopologyNetSectionRow, ...]:
        return tuple(
            self._read_net_section_row(index)
            for index in range(self._net_section_table.rowCount())
        )

    def _collect_state(self) -> TopologyEditorState:
        self._sync_edge_table()
        self._sync_net_section_table()
        return TopologyEditorState(
            members=self._collect_members(),
            stack_layers=self._collect_layers(),
            shear_planes=self._collect_planes(),
            fasteners=self._collect_fasteners(),
            thread_locations=self._collect_threads(),
            design_temperature_c=parse_gui_optional_number(
                self._design_temperature_edit.text(),
                "design_temperature",
            ),
            unmatched_assessment_fastener_ids=self._unmatched_ids,
            edges=self._collect_edges(),
            net_sections=self._collect_net_sections(),
        )

    def _update_interface_summary(self) -> None:
        layer_ids = [
            self._cell_text(self._stack_table, index, 0)
            for index in range(self._stack_table.rowCount())
        ]
        if len(layer_ids) < 2:
            self._interface_summary.setText(self._tr("gui.topology.interface_empty"))
            return
        parts = [
            self._tr(
                "gui.topology.interface_pair",
                first=layer_ids[index],
                second=layer_ids[index + 1],
            )
            for index in range(len(layer_ids) - 1)
        ]
        self._interface_summary.setText("; ".join(parts))

    def _refresh_layer_member_combos(self) -> None:
        member_ids = self._current_member_ids()
        for index in range(self._stack_table.rowCount()):
            current = self._combo_data(self._stack_table, index, 1)
            selected = current if isinstance(current, str) else ""
            self._set_member_combo(index, member_ids, selected)

    def _clear_error(self) -> None:
        self._error_label.setText("")
        self._error_label.setVisible(False)

    def _show_error(self, exc: GuiError) -> None:
        key = _ERROR_DETAIL_KEYS.get(exc.code, "gui.error.invalid_topology")
        self._error_label.setText(
            self._tr("gui.status.error", code=exc.code, detail=self._tr(key))
        )
        self._error_label.setVisible(True)

    def _on_tab_changed(self, index: int) -> None:
        if self._tabs.widget(index) is self._stack_tab:
            self._refresh_layer_member_combos()
            self._update_interface_summary()
        elif self._tabs.widget(index) is self._planes_tab:
            self._refresh_planes()
        elif self._tabs.widget(index) is self._edges_tab:
            self._sync_edges_or_show_error()
        elif self._tabs.widget(index) is self._net_section_tab:
            self._sync_net_sections_or_show_error()

    def _add_member(self) -> None:
        member_id = next_numbered_id("M", self._current_member_ids())
        row = self._members_table.rowCount()
        self._members_table.insertRow(row)
        self._set_text_item(self._members_table, row, 0, member_id)
        self._set_enum_combo(
            self._members_table,
            row,
            1,
            f"topology_member_family_combo_{row}",
            MATERIAL_FAMILY_VALUES,
            "gui.enum.material_family.",
            None,
        )
        self._set_text_item(self._members_table, row, 2, "")
        self._set_text_item(self._members_table, row, 3, "")
        self._set_text_item(self._members_table, row, 4, "")
        self._set_text_item(self._members_table, row, 5, "")
        self._refresh_layer_member_combos()

    def _remove_member(self) -> None:
        selected = sorted(
            {index.row() for index in self._members_table.selectedIndexes()},
            reverse=True,
        )
        if not selected:
            return
        for row in selected:
            self._members_table.removeRow(row)
        self._refresh_layer_member_combos()

    def _add_layer(self) -> None:
        existing = [
            self._cell_text(self._stack_table, index, 0)
            for index in range(self._stack_table.rowCount())
        ]
        layer_id = next_numbered_id("L", existing)
        row = self._stack_table.rowCount()
        self._stack_table.insertRow(row)
        self._set_text_item(self._stack_table, row, 0, layer_id)
        self._set_member_combo(row, self._current_member_ids(), "")
        self._set_optional_number_item(self._stack_table, row, 2, None)
        self._update_interface_summary()
        self._sync_edges_or_show_error()
        self._sync_net_sections_or_show_error()

    def _remove_layer(self) -> None:
        selected = sorted(
            {index.row() for index in self._stack_table.selectedIndexes()},
            reverse=True,
        )
        if not selected:
            return
        for row in selected:
            self._stack_table.removeRow(row)
        self._update_interface_summary()
        self._sync_edges_or_show_error()
        self._sync_net_sections_or_show_error()

    def _selected_layer_row(self) -> int | None:
        selected = sorted({index.row() for index in self._stack_table.selectedIndexes()})
        if len(selected) != 1:
            return None
        return selected[0]

    def _move_layer_up(self) -> None:
        row = self._selected_layer_row()
        if row is None or row == 0:
            return
        self._swap_layer_rows(row, row - 1)
        self._stack_table.selectRow(row - 1)

    def _move_layer_down(self) -> None:
        row = self._selected_layer_row()
        if row is None or row >= self._stack_table.rowCount() - 1:
            return
        self._swap_layer_rows(row, row + 1)
        self._stack_table.selectRow(row + 1)

    def _swap_layer_rows(self, first: int, second: int) -> None:
        members = self._current_member_ids()
        first_id = self._cell_text(self._stack_table, first, 0)
        second_id = self._cell_text(self._stack_table, second, 0)
        first_member = self._combo_data(self._stack_table, first, 1)
        second_member = self._combo_data(self._stack_table, second, 1)
        first_thickness = self._cell_text(self._stack_table, first, 2)
        second_thickness = self._cell_text(self._stack_table, second, 2)
        self._set_text_item(self._stack_table, first, 0, second_id)
        self._set_text_item(self._stack_table, second, 0, first_id)
        self._set_member_combo(
            first,
            members,
            second_member if isinstance(second_member, str) else "",
        )
        self._set_member_combo(
            second,
            members,
            first_member if isinstance(first_member, str) else "",
        )
        first_item = QTableWidgetItem(second_thickness)
        first_item.setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        second_item = QTableWidgetItem(first_thickness)
        second_item.setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._stack_table.setItem(first, 2, first_item)
        self._stack_table.setItem(second, 2, second_item)
        self._update_interface_summary()
        self._sync_net_sections_or_show_error()

    def _refresh_planes(self) -> None:
        try:
            state = self._collect_state()
            reconciled = reconcile_topology_planes(state)
        except GuiError as exc:
            self._show_error(exc)
            return
        self._clear_error()
        self._loading = True
        self._load_planes(reconciled.shear_planes, reconciled.thread_locations)
        self._loading = False
        self._update_interface_summary()

    def _on_ok(self) -> None:
        try:
            state = self._collect_state()
            self._session.replace_assessment_topology(state)
        except GuiError as exc:
            self._show_error(exc)
            return
        self._clear_error()
        self.accept()

    def _on_remove_topology(self) -> None:
        if not self._topology_present:
            return
        if not self._confirm_remove():
            return
        self._session.clear_assessment_topology()
        self.accept()

    def _confirm_remove(self) -> bool:
        box = QMessageBox(self)
        box.setObjectName("topology_remove_confirm")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(self._tr("gui.dialog.remove_topology_title"))
        box.setText(self._tr("gui.dialog.remove_topology_message"))
        confirm = box.addButton(
            self._tr("gui.dialog.remove_topology_confirm"),
            QMessageBox.ButtonRole.AcceptRole,
        )
        box.addButton(
            self._tr("gui.dialog.remove_topology_cancel"),
            QMessageBox.ButtonRole.RejectRole,
        )
        box.exec()
        return box.clickedButton() is confirm
