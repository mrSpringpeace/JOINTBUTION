"""Draw the program icon: two riveted plates pulled apart by a load.

``svg FOLDER`` writes ``icon.svg`` and ``icon_small.svg``. Render both to PNG with
a transparent background at 1024 x 1024 in a web browser; the glow needs SVG
filters that Qt does not draw. ``pack FOLDER ICO PNG`` then reads the two
renderings and writes the Windows icon and the picture for the README.

Sizes up to 32 px use the small drawing with two rivets, thicker lines and no
grid, because fine lines disappear there. After a change, update the SHA-256
values in ``assets/manifest.json``.
"""

# ruff: noqa: E501 - one SVG element stays on one line.

from __future__ import annotations

import argparse
import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QImageWriter

SMALL_SIZES = (16, 24, 32)
LARGE_SIZES = (48, 64, 128, 256)
README_SIZE = 128
CENTER_X, CENTER_Y = 512.0, 516.0


def point(u: float, v: float, z: float) -> tuple[float, float]:
    """Isometric view: u along the load, v across the plates, z up."""

    return CENTER_X + 0.866 * (u + v), CENTER_Y + 0.5 * (v - u) - z


def polygon(points: list[tuple[float, float, float]], style: str) -> str:
    text = " ".join(f"{x:.1f},{y:.1f}" for x, y in (point(*item) for item in points))
    return f'<polygon points="{text}" {style}/>'


def plate(u0: float, u1: float, half: float, z0: float, z1: float, name: str, line: float) -> str:
    top = [(u0, -half, z1), (u1, -half, z1), (u1, half, z1), (u0, half, z1)]
    side = [(u0, half, z0), (u1, half, z0), (u1, half, z1), (u0, half, z1)]
    end = [(u0, -half, z0), (u0, half, z0), (u0, half, z1), (u0, -half, z1)]
    faces = "".join(
        polygon(face, f'fill="url(#{name}-{part})"')
        for face, part in ((top, "top"), (side, "side"), (end, "end"))
    )
    edges = "".join(polygon(face, "") for face in (top, side, end))
    outline = f'fill="none" stroke-linejoin="round" stroke="url(#{name}-line)"'
    return (
        f'{faces}<g {outline} stroke-width="{line * 2.6}" opacity=".55" filter="url(#glow)">{edges}</g>'
        f'<g {outline} stroke-width="{line}">{edges}</g>'
    )


def rivet(u: float, v: float, z: float, radius: float, line: float) -> str:
    x, y = point(u, v, z)
    rx, ry, height = 1.2247 * radius, 0.7071 * radius, 0.95 * radius
    dome = (
        f"M{x - rx:.1f},{y:.1f} C{x - rx:.1f},{y - height * 1.25:.1f} {x + rx:.1f},"
        f"{y - height * 1.25:.1f} {x + rx:.1f},{y:.1f} A{rx:.1f},{ry:.1f} 0 0 1 {x - rx:.1f},{y:.1f}Z"
    )
    shine = (
        f"M{x - rx * 0.55:.1f},{y - height * 0.42:.1f} "
        f"Q{x - rx * 0.25:.1f},{y - height * 0.86:.1f} {x + rx * 0.2:.1f},{y - height * 0.8:.1f}"
    )
    return (
        f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{rx * 1.9:.1f}" ry="{ry * 1.9:.1f}" fill="url(#heat)"/>'
        f'<path d="{dome}" fill="none" stroke="#ff9a2e" stroke-width="{line * 2.4}" opacity=".7" filter="url(#glow)"/>'
        f'<path d="{dome}" fill="url(#rivet)" stroke="#ffe3b0" stroke-width="{line}" stroke-linejoin="round"/>'
        f'<path d="{shine}" fill="none" stroke="#fffaf0" stroke-width="{line * 0.9}" stroke-linecap="round" opacity=".9"/>'
    )


def arrow(u0: float, u1: float, z: float, head: float, line: float, name: str) -> str:
    x0, y0 = point(u0, 0, z)
    x1, y1 = point(u1, 0, z)
    back = u1 - head if u1 > u0 else u1 + head
    ax, ay = point(back, -head * 0.72, z)
    bx, by = point(back, head * 0.72, z)
    lines = (
        f'<path d="M{x0:.1f},{y0:.1f} L{x1:.1f},{y1:.1f}" stroke="url(#{name})"/>'
        f'<path d="M{ax:.1f},{ay:.1f} L{x1:.1f},{y1:.1f} L{bx:.1f},{by:.1f}" stroke="#ffbe66"/>'
    )
    common = 'fill="none" stroke-linecap="round" stroke-linejoin="round"'
    return (
        f'<g {common} stroke-width="{line * 2.4}" opacity=".75" filter="url(#glow)">{lines}</g>'
        f'<g {common} stroke-width="{line}">{lines}</g>'
    )


def gradient(name: str, start: tuple[float, float], end: tuple[float, float], stops: str) -> str:
    items = "".join(
        f'<stop offset="{offset}" stop-color="{color}" stop-opacity="{opacity}"/>'
        for offset, color, opacity in (part.split("/") for part in stops.split())
    )
    return (
        f'<linearGradient id="{name}" gradientUnits="userSpaceOnUse" x1="{start[0]:.0f}" '
        f'y1="{start[1]:.0f}" x2="{end[0]:.0f}" y2="{end[1]:.0f}">{items}</linearGradient>'
    )


def draw(small: bool) -> str:
    half, reach, lap = (132.0, 268.0, 104.0) if not small else (150.0, 285.0, 112.0)
    thickness = 42.0 if not small else 58.0
    line = 6.0 if not small else 20.0
    left, right = point(-reach, 0, 0), point(reach, 0, 0)
    defs = "".join(
        (
            gradient(
                "rim",
                (100, 100),
                (925, 925),
                "0/#6f7c8c/1 .3/#2c3540/1 .55/#8f9cab/1 .8/#252d37/1 1/#66727f/1",
            ),
            gradient("body", (512, 110), (512, 915), "0/#15202c/1 .45/#0a111b/1 1/#03060d/1"),
            gradient(
                "low-top", left, right, "0/#2b55ff/.62 .45/#19a8e8/.6 .62/#ff9a3c/.55 1/#ff9a3c/.4"
            ),
            gradient(
                "low-side", left, right, "0/#1c36c8/.8 .5/#0f86c4/.75 .7/#e07a1c/.7 1/#e07a1c/.6"
            ),
            gradient("low-end", left, right, "0/#2a48e8/.85 1/#1c36c8/.8"),
            gradient("low-line", left, right, "0/#6f9bff/1 .4/#5fd4ff/1 .75/#9ff2ff/1 1/#9ff2ff/1"),
            gradient(
                "up-top", left, right, "0/#ff8a24/.46 .4/#ff8a24/.42 .6/#0c8fb0/.5 1/#19bccb/.52"
            ),
            gradient(
                "up-side", left, right, "0/#d96c10/.8 .4/#d96c10/.75 .62/#0b7f9c/.8 1/#0f9db0/.85"
            ),
            gradient("up-end", left, right, "0/#c8600c/.85 1/#f09030/.85"),
            gradient("up-line", left, right, "0/#ffd08a/1 .4/#d9f3e0/1 .6/#8ff4ff/1 1/#b6fbff/1"),
            gradient(
                "pull-right", right, (right[0] + 110, right[1] - 60), "0/#ff8a1e/.5 1/#ffbe66/1"
            ),
            gradient("pull-left", left, (left[0] - 110, left[1] + 60), "0/#ff8a1e/.5 1/#ffbe66/1"),
            '<radialGradient id="heat"><stop offset="0" stop-color="#ffb14d" stop-opacity=".95"/>'
            '<stop offset=".55" stop-color="#ff7a14" stop-opacity=".45"/>'
            '<stop offset="1" stop-color="#ff7a14" stop-opacity="0"/></radialGradient>',
            '<radialGradient id="rivet" cx=".38" cy=".25" r=".85"><stop offset="0" stop-color="#ffe9c4"/>'
            '<stop offset=".4" stop-color="#ffb04a"/><stop offset="1" stop-color="#a84a06"/></radialGradient>',
            '<radialGradient id="aura"><stop offset="0" stop-color="#1d6fd6" stop-opacity=".42"/>'
            '<stop offset="1" stop-color="#1d6fd6" stop-opacity="0"/></radialGradient>',
            f'<filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="{11 if not small else 16}"/></filter>',
            '<filter id="shadow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="16"/></filter>',
        )
    )
    parts: list[str] = []
    if small:
        parts.append('<rect x="24" y="24" width="976" height="976" rx="200" fill="url(#rim)"/>')
        parts.append('<rect x="54" y="54" width="916" height="916" rx="174" fill="url(#body)"/>')
    else:
        parts.append(
            '<rect x="60" y="76" width="904" height="904" rx="200" fill="#000" opacity=".5" filter="url(#shadow)"/>'
        )
        parts.append('<rect x="48" y="48" width="928" height="928" rx="206" fill="url(#rim)"/>')
        parts.append('<rect x="60" y="60" width="904" height="904" rx="195" fill="#05080d"/>')
        parts.append(
            '<rect x="70" y="70" width="884" height="884" rx="186" fill="url(#body)" stroke="#33404f" stroke-width="4"/>'
        )
        for place in (212, 312, 512, 712, 812):
            shade = ".34" if place == 512 else ".2"
            parts.append(
                f'<path d="M{place},130V894M130,{place}H894" stroke="#4b7ba6" stroke-width="2" opacity="{shade}"/>'
            )
        for x, y in (
            (512, 212),
            (212, 312),
            (812, 312),
            (212, 512),
            (812, 712),
            (512, 812),
            (312, 212),
            (712, 812),
        ):
            parts.append(
                f'<circle cx="{x}" cy="{y}" r="11" fill="#2f9bff" opacity=".3"/><circle cx="{x}" cy="{y}" r="4.5" fill="#7cc8ff"/>'
            )
    parts.append('<ellipse cx="512" cy="520" rx="420" ry="330" fill="url(#aura)"/>')
    arrow_length, head, stroke = (148.0, 62.0, 15.0) if not small else (0.0, 0.0, 0.0)
    if not small:
        parts.append(
            arrow(
                reach + 14, reach + 14 + arrow_length, thickness * 0.5, head, stroke, "pull-right"
            )
        )
    parts.append(plate(-reach, lap, half, -thickness, 0, "low", line))
    parts.append(plate(-lap, reach, half, 0, thickness, "up", line))
    if small:
        spots = [(0.0, -74.0), (0.0, 74.0)]
        radius = 54.0
    else:
        spots = [(52.0, -66.0), (-52.0, -66.0), (52.0, 66.0), (-52.0, 66.0)]
        radius = 31.0
    for u, v in spots:
        parts.append(rivet(u, v, thickness, radius, line * 0.8))
    if not small:
        parts.append(
            arrow(
                -reach - 14, -reach - 14 - arrow_length, -thickness * 0.5, head, stroke, "pull-left"
            )
        )
    # The large icon has the same margin around the frame as the BEAMER icon.
    frame = "<g>" if small else '<g transform="translate(512 512) scale(.93) translate(-512 -512)">'
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">'
        f"<defs>{defs}</defs>{frame}{''.join(parts)}</g></svg>\n"
    )


def png_bytes(image: QImage, size: int) -> bytes:
    scaled = image.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QImageWriter()
    writer.setDevice(buffer)
    writer.setFormat(QByteArray(b"PNG"))
    if not writer.write(scaled):
        raise RuntimeError("Qt could not write the PNG data.")
    return bytes(buffer.data().data())


def ico_bytes(pictures: list[tuple[int, bytes]]) -> bytes:
    """Windows icon file with one PNG per size; a width of 256 is stored as 0."""

    offset = 6 + 16 * len(pictures)
    header = struct.pack("<HHH", 0, 1, len(pictures))
    for size, data in pictures:
        side = size % 256
        header += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return header + b"".join(data for _, data in pictures)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    svg = commands.add_parser("svg")
    svg.add_argument("folder", type=Path)
    pack = commands.add_parser("pack")
    pack.add_argument("folder", type=Path)
    pack.add_argument("ico", type=Path)
    pack.add_argument("png", type=Path)
    arguments = parser.parse_args()
    folder: Path = arguments.folder
    if arguments.command == "svg":
        for name, small in (("icon.svg", False), ("icon_small.svg", True)):
            (folder / name).write_text(draw(small=small), encoding="utf-8", newline="\n")
        return 0
    large_image = QImage(str(folder / "icon.png"))
    small_image = QImage(str(folder / "icon_small.png"))
    if large_image.isNull() or small_image.isNull():
        raise SystemExit("icon.png or icon_small.png is missing in the folder.")
    pictures = [(size, png_bytes(small_image, size)) for size in SMALL_SIZES]
    pictures += [(size, png_bytes(large_image, size)) for size in LARGE_SIZES]
    arguments.ico.write_bytes(ico_bytes(pictures))
    arguments.png.write_bytes(png_bytes(large_image, README_SIZE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
