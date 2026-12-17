#!/usr/bin/env python3
"""Ordinary Python script/module importing brace-syntax modules at runtime.

Run as a script:
    python3 python_client.py

Or import it as a normal Python module:
    import python_client
    print(python_client.build_report())
"""

from __future__ import annotations

import brace_import  # noqa: F401  # pyright: ignore[reportUnusedImport]  # installs the .by import hook

from samples.shapes import Circle, Rectangle, geometry


def build_report() -> dict[str, object]:
    shapes = geometry.build_defaults()
    shapes.append(Circle(1.5))
    shapes.append(Rectangle(2.0, 5.5))
    return {
        "geometry_file": geometry.__file__,
        "areas": geometry.describe(shapes),
        "diagonal": Rectangle(3.0, 4.0).diagonal(),
    }


def main() -> None:
    report = build_report()
    print("loaded geometry from:", report["geometry_file"])
    print("areas by type:", report["areas"])
    print("3x4 rectangle diagonal:", report["diagonal"])


if __name__ == "__main__":
    main()
