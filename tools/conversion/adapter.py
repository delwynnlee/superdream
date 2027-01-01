"""Generate one revision-specific, read-only iOS package and a data-only scene."""

import ctypes
import json
import re
import subprocess
import sys
from pathlib import Path
from string import Template

from . import observe

TEMPLATES = Path(__file__).with_name("templates")
SOURCES = ("Board.swift", "Controller.swift", "Bridge.h", "Observation.h", "Observation.c")


def generate(package: Path, assets: Path, name: str, revision: str, mapping: dict, terrain: dict):
    """Only called with approved observations and new, private staging paths."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
        raise ValueError("Invalid module name")
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("Invalid cartridge revision")

    # Validate every interpolated token, even when called independently of the CLI.
    observe.validate(mapping)
    ram = mapping["kind"] == "ram"
    params = dict(width=1, x=0, y=0, red=0, green=0, count=0)
    params.update(mapping)
    params["guard_offset"], params["guard_value"] = mapping.get("guard", [0, 0])
    params["guarded"] = int("guard" in mapping)
    left, top, right, bottom = mapping["bounds"]
    params.update(name=name, revision=revision, left=left, top=top, right=right, bottom=bottom,
                  is_ram=int(ram), ram_size=observe.RAM if ram else 0)

    if not isinstance(terrain, dict) or set(terrain) != {"rows"}:
        raise ValueError("Expected terrain rows")
    rows = terrain["rows"]
    if not (isinstance(rows, list) and 2 <= len(rows) <= 32 and
            all(isinstance(row, str) and 2 <= len(row) == len(rows[0]) <= 32
                and set(row) <= set(".#~*+") for row in rows)):
        raise ValueError("Invalid terrain")
    if package.exists() or assets.exists():
        raise FileExistsError("Expected fresh staging directories")
    package.mkdir(parents=True)
    assets.mkdir(parents=True)
    (package / "Sources").mkdir()
    manifest = {"entry": name + "Package", "style": "Meadow", "bridge": "Bridge.h"}
    (package / "package.json").write_text(json.dumps(manifest) + "\n")
    (package / "Sources.txt").write_text("".join(f"{src}\n" for src in SOURCES))
    (package / "LICENSE").write_bytes((TEMPLATES.parents[2] / "LICENSE").read_bytes())
    for filename in ("Package.swift", *SOURCES):
        directory = package if filename == "Package.swift" else package / "Sources"
        template = Template((TEMPLATES / (filename + ".in")).read_text(encoding="utf-8"))
        (directory / filename).write_text(template.substitute(params), encoding="utf-8")
    (assets / "scene.json").write_text(json.dumps({"version": 1, "rows": rows}) + "\n")


def compile_reader(package: Path, name: str, output: Path):
    """Replay the iOS reader itself. Only compile trusted, freshly rendered sources."""
    if output.exists() or output.is_symlink():
        raise FileExistsError("Use a fresh temporary library path")
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-dynamiclib" if sys.platform == "darwin" else "-shared", "-fPIC",
                    str(package / "Sources" / "Observation.c"), "-o", str(output)],
                   check=True, timeout=60)
    reader = getattr(ctypes.CDLL(str(output.resolve())), f"sd{name}Read")
    coordinate = ctypes.c_int32
    pointer = ctypes.POINTER(coordinate)
    reader.argtypes = [ctypes.c_char_p, ctypes.c_size_t, pointer, pointer]
    reader.restype = ctypes.c_bool

    def observe(data: bytes):
        x, y = coordinate(), coordinate()
        if reader(data, len(data), ctypes.byref(x), ctypes.byref(y)):
            return x.value, y.value
        return None

    return observe
