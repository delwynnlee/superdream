"""Infer XY hypotheses from local GBA captures and replay a proposed reader."""

import json
from pathlib import Path

RAM = 256 * 1024
WIDTH, HEIGHT = 240, 160
SCREEN = [0, 0, WIDTH - 1, HEIGHT - 1]
AXES = ((16, 32), (128, 64))  # positive, negative in screen coordinates


def _plain(path, size):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
        raise ValueError(f"Missing, linked or wrong-sized trace file: {path.name}")
    data = path.read_bytes()
    if len(data) != size:
        raise ValueError(f"Trace changed while reading {path.name}")
    return data


def frames(folder: Path):
    """Read only the sequential capture files. Paths in JSON never select a file."""
    index = folder / "frames.jsonl"
    if (folder.is_symlink() or index.is_symlink() or not index.is_file()
            or not 0 < index.stat().st_size <= 2**21):
        raise ValueError("Invalid or missing frames.jsonl")
    with index.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream):
            if number >= 4096 or len(line) > 512:
                raise ValueError("Trace exceeds capture limits")
            item = json.loads(line)
            ram, rgb = f"{number:06}.ram", f"{number:06}.rgba"
            if (not isinstance(item, dict) or type(item.get("frame")) is not int
                    or item["frame"] != number or item.get("ewram") != ram
                    or item.get("rgba") != rgb or type(item.get("keys")) is not int
                    or not 0 <= item["keys"] < 1024):
                raise ValueError(f"Invalid trace entry at frame {number}")
            yield item["keys"], _plain(folder / ram, RAM), _plain(folder / rgb, WIDTH * HEIGHT * 4)


def validate(mapping):
    """Check exactly the fields accepted by the generated reader."""
    def integers(*fields):
        return all(type(mapping.get(key)) is int for key in fields)

    if not isinstance(mapping, dict):
        raise ValueError("Expected a mapping object")
    bounds = mapping.get("bounds")
    if (not isinstance(bounds, list) or len(bounds) != 4 or any(type(i) is not int for i in bounds)
            or not 0 <= bounds[0] < bounds[2] or not 0 <= bounds[1] < bounds[3]):
        raise ValueError("Expected inclusive [left, top, right, bottom] bounds")
    if mapping.get("kind") == "ram":
        if (set(mapping) - {"guard"} != {"kind", "x", "y", "width", "bounds"}
                or not integers("x", "y", "width") or mapping["width"] not in (1, 2)):
            raise ValueError("Expected a one- or two-byte RAM reader")
        if "guard" in mapping:
            guard = mapping["guard"]
            if (not isinstance(guard, list) or len(guard) != 2 or
                    any(type(v) is not int for v in guard) or
                    not 0 <= guard[0] < RAM or not 0 <= guard[1] < 256):
                raise ValueError("Expected a scene guard [EWRAM offset, expected byte]")
        x, y, width = mapping["x"], mapping["y"], mapping["width"]
        if (min(x, y) < 0 or max(x, y) + width > RAM or abs(x - y) < width
                or max(bounds) >= 1 << (8 * width)):
            raise ValueError("RAM offsets overlap or exceed the reader's range")
    elif mapping.get("kind") == "marker":
        if (set(mapping) != {"kind", "red", "green", "count", "bounds"}
                or not integers("red", "green", "count")
                or not 0 <= mapping["red"] <= 255 or not 0 <= mapping["green"] <= 255
                or bounds[2] >= WIDTH or bounds[3] >= HEIGHT
                or not 1 <= mapping["count"] <= (bounds[2]-bounds[0]+1) * (bounds[3]-bounds[1]+1)):
            raise ValueError("Invalid pixel marker or screen bounds")
    else:
        raise ValueError("Unknown mapping kind")


def _read(ram, rgba, mapping):
    left, top, right, bottom = mapping["bounds"]
    if mapping["kind"] == "ram":
        if "guard" in mapping:
            offset, value = mapping["guard"]
            if ram[offset] != value:
                return None
        width = mapping["width"]
        x, y = (int.from_bytes(ram[i:i+width], "little") for i in (mapping["x"], mapping["y"]))
        return [x, y] if left <= x <= right and top <= y <= bottom else None

    pair = bytes((mapping["red"], mapping["green"]))
    sx = sy = total = 0
    for y in range(top, bottom + 1):
        row = y * WIDTH * 4
        start, stop = row + left * 4, row + (right + 1) * 4
        while (index := rgba.find(pair, start, stop)) != -1:
            start = index + 1
            if index % 4 == 0:
                sx += (index - row) // 4
                sy += y
                total += 1
                if total > mapping["count"]:
                    return None
    return [sx // total, sy // total] if total == mapping["count"] else None


def replay(folder: Path, mapping: dict):
    """Absolute XY per frame. None means the adapter should show Classic."""
    validate(mapping)
    return [_read(ram, rgba, mapping) for _, ram, rgba in frames(folder)]


def _markers(rgba):
    # Detect singleton markers and Grove-style crosses. Use all four channels
    # for byte stride, but match just red and green as the runtime does.
    groups = {}
    for index, pair in enumerate(zip(rgba[::4], rgba[1::4])):
        pixels = groups.setdefault(pair, [])
        if len(pixels) <= 5:
            pixels.append(index)
    for pair, pixels in groups.items():
        count = len(pixels)
        if count == 5:
            center = pixels[2]
            if (center % WIDTH in (0, WIDTH - 1)
                    or pixels != [center - WIDTH, center - 1, center, center + 1, center + WIDTH]):
                continue
        elif count == 1:
            center = pixels[0]
        else:
            continue
        yield (*pair, count), (center % WIDTH, center // WIDTH)


def _evidence(values, directions):
    # Movement may trail a button press. Compare sign, not speed: a fixed-point
    # world coordinate can advance by hundreds of units each frame.
    attempts = []
    for lag in (0, 1, 2):
        positive = negative = expected = wrong = drift = 0
        for i in range(1, len(values)):
            direction = directions[i-lag] if i >= lag else 0
            expected += direction != 0
            before, after = values[i-1], values[i]
            if before is None or after is None or before == after:
                continue
            if not direction:
                drift += 1
            elif (after - before) * direction < 0:
                wrong += 1
            elif direction > 0:
                positive += 1
            else:
                negative += 1
        score = (positive + negative) / max(1, expected + drift)
        attempts.append(dict(score=round(score, 4), lag=lag, positive=positive,
                             negative=negative, wrong=wrong, drift=drift, expected=expected,
                             strong=min(positive, negative) >= 3 and score >= 0.85 and not wrong))
    return max(attempts, key=lambda a: (a["strong"], a["score"]))


def analyze(folder: Path):
    """Rank observed motion. Never resolve two equally plausible sources by address."""
    keys, tracks, notes = [], {}, []
    changed = {button: 0 for pair in AXES for button in pair}
    previous, last_picture = None, None
    points = None
    marker_limit = False
    for mask, ram, rgba in frames(folder):
        keys.append(mask)
        # A big integer XOR computes changed bits in C even on a minimal host.
        current = int.from_bytes(ram, "little")
        if previous is not None:
            diff = previous ^ current
            for button in changed:
                if mask & button:
                    changed[button] |= diff
        previous = current
        if marker_limit or not (mask & 0xf0 or tracks):
            last_picture = rgba
            points = None
            continue
        if points is None or rgba != last_picture:
            points = dict(_markers(rgba))
        if not tracks and points:
            if len(points) > 256:
                notes.append("Too many marker colors. Use a manual reader.")
                marker_limit = True
                continue
            # Seed the first delta against the last idle frame.
            prior = dict(_markers(last_picture)) if last_picture is not None else {}
            for key in points:
                tracks[key] = [None] * (len(keys) - 1)
                if key in prior:
                    tracks[key][-1] = prior[key]
        for key, track in tracks.items():
            track.append(points.get(key))
        last_picture = rgba

    directions = [[int(bool(m & pos)) - int(bool(m & neg)) for m in keys] for pos, neg in AXES]
    # Require activity in both directions per axis before inspecting offsets.
    offsets = []
    for pos, neg in AXES:
        plus, minus = changed[pos].to_bytes(RAM, "little"), changed[neg].to_bytes(RAM, "little")
        offsets.append([i for i in range(RAM) if plus[i] and minus[i]])
    active = set(offsets[0] + offsets[1])
    if len(active) > min(4096, 2_000_000 // len(keys)):
        notes.append("Too many changing RAM bytes. Narrow the probe or select a reader manually.")
        active.clear()
    series = {i: bytearray() for offset in active for i in (offset, offset+1) if i < RAM}
    if series:
        for _, ram, _ in frames(folder):
            for i, series_i in series.items():
                series_i.append(ram[i])

    candidates = []

    def add(mapping, x_fit, y_fit):
        if min(x_fit["score"], y_fit["score"]) >= 0.3:
            candidates.append(dict(mapping=mapping, x=x_fit, y=y_fit,
                                   score=min(x_fit["score"], y_fit["score"]),
                                   strong=x_fit["strong"] and y_fit["strong"]))

    for width in (1, 2):
        ranked = []
        for axis in (0, 1):
            fits = []
            for i in offsets[axis] if active else ():
                values = series[i]
                if width == 2:
                    if i + 1 >= RAM:
                        continue
                    values = [lo + 256 * hi for lo, hi in zip(values, series[i+1])]
                fit = _evidence(values, directions[axis])
                if fit["score"] >= 0.3:
                    fits.append((i, fit, max(values)))
            fits.sort(key=lambda f: (f[1]["strong"], f[1]["score"]), reverse=True)
            if len(fits) > 10 and fits[10][1]["strong"]:
                notes.append("Too many plausible offsets. Test a more varied movement sequence.")
            ranked.append(fits[:10])
        for x, x_fit, xmax in ranked[0]:
            for y, y_fit, ymax in ranked[1]:
                # Skip overlapping reads and wider aliases with no observed high byte.
                if abs(x - y) < width or (width == 2 and max(xmax, ymax) < 256):
                    continue
                bounds = [0, 0, max(WIDTH - 1, xmax), max(HEIGHT - 1, ymax)]
                add(dict(kind="ram", x=x, y=y, width=width, bounds=bounds), x_fit, y_fit)
    for (red, green, count), track in tracks.items():
        fits = [_evidence([p[a] if p else None for p in track], directions[a]) for a in (0, 1)]
        add(dict(kind="marker", red=red, green=green, count=count, bounds=SCREEN.copy()), *fits)

    candidates.sort(key=lambda c: (c["strong"], c["score"]), reverse=True)
    strong = [c for c in candidates if c["strong"]]
    chosen = None
    if len(strong) > 1:
        notes.append("Multiple plausible readers. Check the mapping against another replay.")
    elif not strong:
        notes.append("Needs sustained movement in both directions on both axes. Check the boot sequence.")
    elif not notes:
        chosen = strong[0]["mapping"]
    return dict(frames=len(keys), candidates=candidates[:12], mapping=chosen, diagnostics=notes)
