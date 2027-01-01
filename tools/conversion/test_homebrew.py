"""Exercise the real local ROM path on a second original GBA program."""
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.conversion.examples import brook
from tools.conversion import capture, pipeline


@unittest.skipUnless((capture.ROOT / ".local/mgba-0.10.5/CMakeLists.txt").is_file()
                     and shutil.which("cmake") and any(map(shutil.which, ("xcrun", "clang", "zig"))),
                     "prepare mGBA, CMake and an ARM assembler for the Brook integration")
class HomebrewTest(unittest.TestCase):
    def test_local_cartridge_to_validated_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            rom = root / "Brook.gba"
            rom.write_bytes(brook())
            path = root / "Brook3D"
            path.mkdir()
            pipeline.initialize(path, "rom", rom)
            plan = pipeline.load_plan(path)
            plan["terrain"] = dict(offset=0, columns=6, rows=4, stride=6,
                                   tiles={"0": ".", "1": "#", "2": "~", "3": "+"})
            plan["checks"] = [[0, 100, 60], [12, 100, 52], [28, 89, 52],
                              [45, 89, 65], [69, 103, 65]]
            pipeline.write(path / "plan.json", plan)
            result = pipeline.run(path)
            report = result["report"]
            self.assertEqual(report["mapping"], dict(kind="ram", width=1, x=64, y=80,
                                                     bounds=[0, 0, 239, 159]))
            self.assertEqual(report["replay"]["checks"], 5)
            self.assertEqual(report["replay"]["native_frames"], 70)
            self.assertEqual(report["terrain"], "EWRAM")
            scene = pipeline.read(next(path.glob("generate-*/assets/scene.json")))
            self.assertEqual(scene["rows"], ["#..~.#", "...~..", ".++++.", "#..~.#"])
            self.assertTrue(Path(result["archive"]).is_file())
            # Cross-check each reported coordinate against the visible square in Classic.
            holdout = next(path.glob("record-*/holdout"))
            for i, (x, y) in enumerate(pipeline.read(Path(result["replay"]))["positions"]):
                picture = (holdout / f"{i:06d}.rgba").read_bytes()
                self.assertEqual(picture.find(b"\xff\xff\xff"), 4 * (240 * y + x), i)
