"""Exercise trace inference with invented inputs only."""

import json
from pathlib import Path
import tempfile
import unittest

from tools.conversion import observe


class ReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.index = self.root / "frames.jsonl"

    def capture(self, width=1, marker=False, duplicate=False, idle=False):
        x, y = (252, 258) if width == 2 else (100, 80)
        keys = [0, 0] + [k for k in (16, 32, 64, 128) for _ in range(6)] + [0, 0]
        trajectory = []
        ram = bytearray(observe.RAM)
        with self.index.open("w") as stream:
            for i, key in enumerate(keys):
                if not idle:
                    x += (key == 16) - (key == 32)
                    y += (key == 128) - (key == 64)
                trajectory.append([x, y])
                rgba = bytearray(240 * 160 * 4)
                ram[0], ram[1] = i, key  # timer and held-button decoys
                if marker:
                    for d in (-240, -1, 0, 1, 240):
                        start = ((y * 240 + x) + d) * 4
                        rgba[start:start+4] = bytes((23, 55, i, 255))
                else:
                    ram[8:8+width] = x.to_bytes(width, "little")
                    ram[14:14+width] = y.to_bytes(width, "little")
                    if duplicate:
                        ram[101] = x
                a, b = f"{i:06d}.ram", f"{i:06d}.rgba"
                (self.root / a).write_bytes(ram)
                (self.root / b).write_bytes(rgba)
                print(json.dumps(dict(frame=i, keys=key, ewram=a, rgba=b)), file=stream)
        return trajectory

    def test_ram_width_and_bounds(self):
        for width in (1, 2):
            points = self.capture(width=width)
            result = observe.analyze(self.root)
            mapping = result["mapping"]
            self.assertIsNotNone(mapping, result)
            self.assertEqual((mapping["x"], mapping["y"], mapping["width"]), (8, 14, width))
            self.assertEqual(observe.replay(self.root, mapping), points)
            self.assertIsNone(observe.replay(self.root, dict(mapping, bounds=[0, 0, 90, 90]))[0])

    def test_grove_cross_and_missing_pixels(self):
        points = self.capture(marker=True)
        result = observe.analyze(self.root)
        mapping = result["mapping"]
        self.assertEqual(mapping, dict(kind="marker", red=23, green=55, count=5,
                                       bounds=[0, 0, 239, 159]))
        self.assertEqual(observe.replay(self.root, mapping), points)
        # A duplicate matching color elsewhere is ignored outside the ROI.
        file = self.root / "000002.rgba"
        file.write_bytes(bytes((23, 55, 0, 0)) + file.read_bytes()[4:])
        self.assertIsNone(observe.replay(self.root, mapping)[2])
        self.assertEqual(observe.replay(self.root, dict(mapping, bounds=[1, 0, 239, 159])), points)

    def test_unresolved_hypotheses(self):
        self.capture(duplicate=True)
        result = observe.analyze(self.root)
        self.assertIsNone(result["mapping"])
        self.assertGreaterEqual(len(result["candidates"]), 2)
        self.capture(idle=True)
        self.assertIsNone(observe.analyze(self.root)["mapping"])

    def test_delayed_single_pixel(self):
        points = self.capture(marker=True)
        delayed = [points[0]] + points[:-1]
        for i, (x, y) in enumerate(delayed):
            video = bytearray(240 * 160 * 4)
            start = 4 * (240 * y + x)
            video[start:start+2] = bytes((40, 50))
            (self.root / f"{i:06d}.rgba").write_bytes(video)
        result = observe.analyze(self.root)
        self.assertEqual(result["candidates"][0]["x"]["lag"], 1)
        self.assertEqual(observe.replay(self.root, result["mapping"]), delayed)

    def test_invalid_readers(self):
        valid = dict(kind="ram", x=8, y=14, width=2, bounds=[0, 0, 239, 159])
        for update in ({"width": True}, {"x": 13}, {"x": observe.RAM-1},
                       {"y": -1}, {"bounds": [7, 0, 7, 10]}, {"kind": "color"}):
            with self.assertRaises(ValueError):
                observe.validate(dict(valid, **update))

    def test_unsafe_or_corrupt_trace(self):
        self.capture()
        metadata = self.index.read_text()
        for malformed in (metadata.replace("000000.ram", "../other.ram"),
                          metadata.replace('"frame": 0', '"frame": 1'),
                          metadata.replace('"keys": 0', '"keys": -1')):
            self.index.write_text(malformed)
            with self.assertRaises(ValueError):
                next(observe.frames(self.root))
        self.index.write_text(metadata)
        ram = self.root / "000000.ram"
        ram.unlink()
        ram.symlink_to("000001.ram")
        with self.assertRaises(ValueError):
            next(observe.frames(self.root))
        ram.unlink()
        ram.write_bytes(b"")
        with self.assertRaises(ValueError):
            next(observe.frames(self.root))
