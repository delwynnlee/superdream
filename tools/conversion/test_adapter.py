"""Exercise generated sources against the console generator and a real host compiler."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from ios.Console import build
from tools.conversion import adapter, observe


class AdapterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.package = self.root / "Packages" / "Marigold"
        self.assets = self.root / "assets"
        self.terrain = {"rows": ["..#.", "~.*+"]}
        self.ram = dict(kind="ram", x=1, y=262142, width=2, bounds=[40, 20, 1100, 65535])
        self.revision = "12ab" * 10

    def generate(self, mapping):
        adapter.generate(self.package, self.assets, self.package.name,
                         self.revision, mapping, self.terrain)

    def test_package_registered_and_scene_is_data_only(self):
        self.generate(self.ram)
        with patch.object(build, "IOS", self.root):
            package, = build.select()
            self.assertEqual(package.entry, "MarigoldPackage")
            self.assertIn("MarigoldPackage.self", build.registry([package]))
            self.assertIn("Packages/Marigold/Sources/Observation.c", package.code)
            self.assertIn("SWIFT_OBJC_BRIDGING_HEADER", package.settings)
        self.assertEqual(list(self.assets.iterdir()), [self.assets / "scene.json"])
        self.assertEqual(json.loads((self.assets / "scene.json").read_bytes()),
                         dict(self.terrain, version=1))
        self.assertIn(self.revision, (self.package / "Package.swift").read_text())
        if shutil.which("swiftc"):
            subprocess.run(["swiftc", "-frontend", "-parse", *self.package.rglob("*.swift")],
                           check=True, timeout=60)

    def test_reject_invalid_source_parameters_and_existing_output(self):
        for mapping in (dict(self.ram, x="0;"), dict(self.ram, y=262143)):
            with self.assertRaises(ValueError):
                self.generate(mapping)
        for rows in [["."], ["..", "..#"], ["**", "~?"]]:
            with self.assertRaises(ValueError):
                adapter.generate(self.package, self.assets, "Marigold", self.revision,
                                 self.ram, {"rows": rows})
        self.assertFalse(self.package.exists())
        self.assets.mkdir()
        with self.assertRaises(FileExistsError):
            self.generate(self.ram)
        self.assertFalse(self.package.exists())

    def test_unaligned_ram_reader_at_end_of_bank_and_fallback(self):
        self.generate(self.ram)
        read = adapter.compile_reader(self.package, self.package.name, self.root / "read.so")
        data = bytearray(262144)
        data[1:3] = b"\x03\x02"
        data[-2:] = b"\xff\xff"
        self.assertEqual(read(bytes(data)), (515, 65535))
        self.assertIsNone(read(bytes(data[:-1])))
        self.assertIsNone(read(bytes(len(data))))

    def test_unknown_scene_falls_back_even_when_ram_contains_valid_coordinates(self):
        mapping = dict(self.ram, guard=[42, 7])
        self.generate(mapping)
        read = adapter.compile_reader(self.package, self.package.name, self.root / "read.so")
        data = bytearray(262144)
        data[1], data[-2] = 65, 55
        for scene in (7, 8, 7):
            data[42] = scene
            expected = (65, 55) if scene == 7 else None
            self.assertEqual(read(bytes(data)), expected)
            self.assertEqual(observe._read(data, b"", mapping), list(expected) if expected else None)
        with self.assertRaises(ValueError):
            observe.validate(dict(self.ram, guard=[262144, 2]))

    def test_marker_reader_crops_and_rejects_unexpected_counts(self):
        self.generate(dict(kind="marker", red=241, green=153, count=2, bounds=[8, 12, 239, 159]))
        read = adapter.compile_reader(self.package, self.package.name, self.root / "read.so")
        data = bytearray(240 * 160 * 4)
        for x, y in [(0, 0), (8, 12), (239, 159)]:
            index = 4 * (240 * y + x)
            data[index:index+2] = bytes([241, 153])
        self.assertEqual(read(bytes(data)), (123, 85))
        self.assertIsNone(read(bytes(data[:-1])))
        data[-8:-6] = bytes([241, 153])
        self.assertIsNone(read(bytes(data)))
        self.assertIsNone(read(bytes(len(data))))
