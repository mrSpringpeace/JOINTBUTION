"""The program icon is packaged and holds every size that Windows asks for."""

from __future__ import annotations

import struct

from jointbution.gui.app import ICON_PATH


def test_icon_file_holds_the_windows_sizes() -> None:
    data = ICON_PATH.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert (reserved, kind) == (0, 1)
    sizes = []
    for index in range(count):
        width, height = struct.unpack_from("<BB", data, 6 + 16 * index)
        length, offset = struct.unpack_from("<II", data, 6 + 16 * index + 8)
        assert width == height
        assert data[offset : offset + 8] == b"\x89PNG\r\n\x1a\n"
        assert offset + length <= len(data)
        sizes.append(width or 256)
    assert sizes == [16, 24, 32, 48, 64, 128, 256]


def test_qt_loads_the_icon() -> None:
    from PySide6.QtGui import QImageReader

    reader = QImageReader(str(ICON_PATH))
    assert reader.imageCount() == 7
    assert not reader.read().isNull()
