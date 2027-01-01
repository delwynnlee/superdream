"""Exercise capture protections and an original tiny input-to-RAM test program."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.conversion import capture, observe


def input_fixture():
    # Original ARM7TDMI test code. No SDK, asset, BIOS or assembler required.
    header = bytearray(192)
    struct.pack_into("<I", header, 0, 0xEA00002E)  # branch to 0xC0
    header[0xB2] = 0x96
    code = [
        0xE3A00301, 0xE3A01402, 0xE3A02405,  # r0 = IO, r1 = EWRAM, r2 = palette
        0xE3A03000, 0xE3A04000, 0xE1C030B0,  # zero r3/r4 and clear forced blank
        0xE2800E13,                         # r0 += 0x130 (KEYINPUT)
        0xE1D030B0, 0xE1E03003, 0xE1C130B0,  # read active-low buttons, invert, save
        0xE1844003, 0xE1C140B2,             # also save the union of buttons seen
        0xE1C230B0, 0xEAFFFFF8,             # update backdrop color and poll again
    ]
    return header + struct.pack(f"<{len(code)}I", *code)


class CaptureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rom = self.root / "test.gba"
        self.rom.write_bytes(input_fixture())
        self.trace = self.root / "trace"

    def test_reject_oversized_or_invalid_inputs(self):
        for schedule, boot in (([], []), ([0] * 4097, []), ([False], []), ([1024], []),
                               ([0], [-1]), ([0], [0] * 18001)):
            with self.assertRaises(ValueError):
                capture.record(self.rom, schedule, self.trace, boot=boot)
        self.assertFalse(self.trace.exists())

    def test_preserve_existing_trace(self):
        self.trace.mkdir()
        (self.trace / "notes").write_text("keep")
        with self.assertRaises(FileExistsError):
            capture.record(self.rom, [1], self.trace)
        self.assertEqual((self.trace / "notes").read_text(), "keep")

    def test_timeout_cleans_up(self):
        with patch.object(capture, "build", return_value=Path("probe")), \
                patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("probe", 300)):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                capture.record(self.rom, [1], self.trace)
        self.assertEqual(list(self.root.iterdir()), [self.rom])

    @unittest.skipUnless((capture.ROOT / ".local/mgba-0.10.5/CMakeLists.txt").is_file()
                         and shutil.which("cmake"), "prepare mGBA and CMake for native replay")
    def test_native_capture(self):
        self.rom.with_suffix(".sav").write_bytes(b"keep")
        schedule = [16, 16, 128, 128, 1]
        self.trace.mkdir()
        capture.record(self.rom, schedule, self.trace, boot=[2] * 5)
        frames = list(observe.frames(self.trace))
        self.assertEqual([key for key, _, _ in frames], schedule)
        self.assertEqual([struct.unpack_from("<H", ram)[0] & 1023 for _, ram, _ in frames],
                         schedule)
        self.assertEqual(struct.unpack_from("<H", frames[-1][1], 2)[0] & 1023, 2 | 16 | 128 | 1)
        self.assertNotEqual(frames[1][2], frames[3][2])
        self.assertEqual(self.rom.read_bytes(), input_fixture())
        self.assertEqual(self.rom.with_suffix(".sav").read_bytes(), b"keep")
        self.assertEqual(len(list(self.trace.iterdir())), 1 + 2 * len(schedule))


if __name__ == "__main__":
    unittest.main()
