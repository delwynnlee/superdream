"""Reproducible controller trials, terrain decoding and independent replay checks."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import adapter, observe

# mGBA masks. Runs start at power-on with no player save.
KEYS = {"idle": 0, "a": 1, "b": 2, "select": 4, "start": 8, "right": 16,
        "left": 32, "up": 64, "down": 128, "r": 256, "l": 512}
DISCOVERY = [["idle", 4], ["right", 12], ["idle", 4], ["down", 10], ["idle", 4],
             ["left", 12], ["idle", 4], ["up", 10], ["idle", 5]]
HOLDOUT = [["idle", 5], ["up", 8], ["idle", 5], ["left", 11], ["idle", 4],
           ["down", 13], ["idle", 4], ["right", 14], ["idle", 6]]
GARDEN = {"rows": [
    "..**....~.....*..",
    ".*......~......*.",
    "....#...+...#....",
    "........+........",
    "..+++++++++++++..",
    "........+........",
    ".*......+.....#..",
    "..*....~~.....*..",
    "......~~......**.",
]}


def expand(runs, maximum=4096):
    result = []
    if not isinstance(runs, list):
        raise ValueError("Expected [buttons, frame count] pairs")
    for buttons, count in runs:
        if type(count) is not int or not 1 <= count <= maximum - len(result):
            raise ValueError(f"Expected positive counts totalling at most {maximum} frames")
        mask = 0
        for key in buttons.split("+"):
            if key not in KEYS:
                raise ValueError(f"Unknown button {key!r}")
            mask |= KEYS[key]
        if mask & 48 == 48 or mask & 192 == 192:
            raise ValueError("Opposing D-pad directions")
        result.extend([mask] * count)
    return result


def synthetic(schedule, destination):
    """Exercise the full data path without relying on Xcode, a ROM or mGBA."""
    destination.mkdir()
    memory = bytearray(256 * 1024)
    blank = bytes(240 * 160 * 4)
    x, y = 120, 80
    with (destination / "frames.jsonl").open("x") as stream:
        for i, keys in enumerate(schedule):
            x += bool(keys & 16) - bool(keys & 32)
            y += bool(keys & 128) - bool(keys & 64)
            memory[32], memory[48] = x, y
            memory[64] = i % 256  # a distractor
            ram, rgba = f"{i:06}.ram", f"{i:06}.rgba"
            (destination / ram).write_bytes(memory)
            (destination / rgba).write_bytes(blank)
            stream.write(json.dumps(dict(frame=i, keys=keys, ewram=ram, rgba=rgba)) + "\n")


def terrain(spec, trace):
    """Turn a known static, byte-per-cell EWRAM map into a symbolic grid."""
    if set(spec) == {"rows"}:
        return spec  # validated by the package generator
    if set(spec) != {"offset", "columns", "rows", "stride", "tiles"}:
        raise ValueError("Expected literal terrain rows or offset, columns, rows, stride, tiles")
    offset, cols, rows, stride = (spec[k] for k in ("offset", "columns", "rows", "stride"))
    if (any(type(v) is not int for v in (offset, cols, rows, stride))
            or not 2 <= rows <= 32 or not 2 <= cols <= 32 or stride < cols or offset < 0
            or offset + (rows - 1) * stride + cols > 262144):
        raise ValueError("Invalid byte tile grid")
    palette = spec["tiles"]
    if not isinstance(palette, dict) or any(v not in list(".#~*+") for v in palette.values()):
        raise ValueError("Each tile ID needs one supported symbol")
    result = None
    for _, memory, _ in observe.frames(trace):
        try:
            grid = ["".join(palette[str(value)] for value in memory[i:i+cols])
                    for i in range(offset, offset + rows * stride, stride)]
        except KeyError as exc:
            raise ValueError(f"No terrain symbol for tile {exc}. Check boot, offset and tiles.") from exc
        if result is not None and grid != result:
            raise ValueError("The captured map changes during play. Narrow the trial to one scene.")
        result = grid
    return {"rows": result}


def verify(package, name, mapping, trace, schedule, checks, *, automatic=True):
    """Require positive movement evidence beyond an agreement between two readers."""
    expected = observe.replay(trace, mapping)
    if len(expected) != len(schedule):
        raise ValueError("Holdout frame count mismatch")
    if not isinstance(checks, list):
        raise ValueError("Expected a list of [frame, x, y] checkpoints")
    for index, x, y in checks:
        if (any(type(v) is not int for v in (index, x, y))
                or not 0 <= index < len(expected) or expected[index] != [x, y]):
            raise ValueError(f"Position check failed at holdout frame {index}")
    directions = {16: (0, 1), 32: (0, -1), 64: (1, -1), 128: (1, 1)}
    matches = dict.fromkeys(directions, 0)
    disagreements = drift = attempts = 0
    with TemporaryDirectory() as tmp:
        read = adapter.compile_reader(package, name, Path(tmp) / "reader.so")
        for i, (keys, memory, video) in enumerate(observe.frames(trace)):
            actual = read(memory if mapping["kind"] == "ram" else video)
            position = expected[i]
            if keys != schedule[i] or (list(actual) if actual is not None else None) != position:
                raise ValueError(f"Native reader or input mismatch at holdout frame {i}")
            # Ignore the first two frames after a direction change for display latency.
            dpad = keys & 240
            if i < 2 or dpad != schedule[i-1] & 240 or dpad != schedule[i-2] & 240:
                continue
            if dpad in directions:
                attempts += 1
            if not position or not expected[i-1]:
                continue
            if dpad in directions:
                axis, sign = directions[dpad]
                delta = (position[axis] - expected[i-1][axis]) * sign
                if delta > 0:
                    matches[dpad] += 1
                elif delta < 0:
                    disagreements += 1
            elif dpad == 0 and position != expected[i-1]:
                drift += 1
    valid = len(expected) - expected.count(None)
    matched = sum(matches.values())
    weak = automatic and (min(matches.values()) < 2 or matched < 0.65 * (attempts + drift))
    if (weak or not all(matches.values()) or disagreements > matched / 5
            or valid < 0.8 * len(expected)):
        raise ValueError(f"Holdout lacks reliable motion in all four directions. "
                         f"Matches {matches}, reversed {disagreements}, idle drift {drift}, visible {valid}/{len(expected)}. "
                         "Check mapping, bounds, boot or validation route.")
    return dict(native_frames=len(expected), visible_frames=valid, checks=len(checks),
                matches={key: matches[mask] for key, mask in KEYS.items() if mask in matches},
                reversed_steps=disagreements, idle_drift=drift, positions=expected)
