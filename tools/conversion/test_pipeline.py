"""Integration tests for a resumable job, using only original generated inputs."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ios.Tools import prism_pack
from tools.conversion import pipeline, trials
from tools.conversion.__main__ import execute, exclusive, parser


class PipelineTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        home = Path(root.name).resolve()
        replace = patch.object(pipeline, "HOME", home)
        replace.start()
        self.addCleanup(replace.stop)
        self.path = home / "Orchard"
        self.plan = self.path / "plan.json"
        self.state = self.path / "state.json"

    def cli(self, action, *args):
        return execute(parser().parse_args([action, "Orchard", *args]))

    def change(self, **options):
        pipeline.write(self.plan, dict(pipeline.read(self.plan), **options))

    def test_pause_resume_export_and_idempotence(self):
        self.assertEqual(self.cli("init", "--synthetic")["next"], "record")
        self.assertEqual(self.cli("step")["next"], "analyze")
        self.cli("pause")
        self.assertEqual(self.cli("run")["status"], "paused")
        self.assertEqual(self.cli("status")["completed"], ["record"])
        ready = self.cli("resume")
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["report"]["replay"]["native_frames"], 70)
        self.assertEqual(ready["report"]["replay"]["checks"], 4)
        project = Path(ready["project"])
        self.assertTrue((project / "ios/Packages/Orchard/Package.swift").is_file())
        self.assertFalse((project / "ios/Packages/Grove").exists())
        self.assertFalse(list(project.rglob("*.gba")))
        header, members, digest = prism_pack.inspect(Path(ready["archive"]))
        self.assertEqual(list(members), ["scene.json"])
        self.assertEqual(ready["report"]["revision"], header["revision"])
        self.assertEqual(ready["report"]["archive_sha256"], digest)
        self.assertEqual(self.cli("run"), ready)
        self.assertEqual(self.cli("status"), ready)
        self.change(terrain={"rows": ["..", "~+"]})
        self.assertEqual(self.cli("status")["next"], "generate")
        updated = self.cli("run")
        self.assertEqual(updated["traces"], ready["traces"])
        self.assertNotEqual(updated["archive"], ready["archive"])
        self.assertNotEqual(updated["report"]["generation"], ready["report"]["generation"])
        self.assertTrue(Path(ready["archive"]).is_file())
        Path(updated["archive"]).write_bytes(b"damaged")
        self.assertEqual(self.cli("status")["next"], "pack")
        self.assertEqual(self.cli("run")["report"], updated["report"])

    def test_failure_then_repair(self):
        self.cli("init", "--synthetic")
        self.change(checks=[[12, 99, 99]])
        with self.assertRaisesRegex(ValueError, "Position check failed"):
            self.cli("run")
        blocked = self.cli("status")
        self.assertEqual((blocked["status"], blocked["next"]), ("blocked", "verify"))
        self.assertNotIn("archive", blocked)
        self.change(checks=[[12, 120, 72]])
        self.assertEqual(self.cli("step")["next"], "pack")
        self.assertEqual(self.cli("status")["evidence"], blocked["evidence"])
        (Path(blocked["traces"]) / "discovery/000000.ram").unlink()
        self.assertEqual(self.cli("status")["next"], "record")

    def test_no_movement_stops_before_generation(self):
        self.cli("init", "--synthetic")
        self.change(discovery=[["idle", 15]])
        with self.assertRaisesRegex(ValueError, "No unique"):
            self.cli("run")
        blocked = self.cli("status")
        self.assertEqual(blocked["next"], "generate")
        self.assertIsNone(pipeline.read(Path(blocked["evidence"]))["mapping"])
        self.assertNotIn("archive", blocked)

    def test_interrupted_step_and_exclusive_lock(self):
        self.cli("init", "--synthetic")
        with exclusive(self.path):
            with self.assertRaisesRegex(RuntimeError, "already running"):
                self.cli("step")
        with patch.dict(pipeline.ACTIONS, record=lambda *_: self.interrupt()):
            with self.assertRaises(KeyboardInterrupt):
                self.cli("run")
        self.assertEqual(self.cli("status")["next"], "record")
        self.assertEqual(self.cli("step")["completed"], ["record"])

    @staticmethod
    def interrupt():
        raise KeyboardInterrupt()

    def test_input_change_requires_distinct_job(self):
        rom = self.path.parent / "demo.gba"
        rom.write_bytes(bytes(4096))
        self.cli("init", "--rom", str(rom))
        with self.assertRaisesRegex(ValueError, "different input"):
            self.cli("init", "--sample")
        rom.write_bytes(b"changed" * 128)
        with self.assertRaisesRegex(ValueError, "Cartridge changed"):
            self.cli("run")

    def test_job_names_and_trials(self):
        for name in ("../Foo", "Driver", "Test-Game", "SuperdreamTest", "Grove", "SceneKit"):
            with self.assertRaises(ValueError):
                pipeline.directory(name)
        for runs in ([["left+right", 3]], [["a", 0]], [["a", True]], [["idle", 4097]]):
            with self.assertRaises(ValueError):
                trials.expand(runs)
        self.assertEqual(trials.expand([["a+right", 2]]), [17, 17])

    def test_held_button_and_dynamic_terrain_rejection(self):
        self.cli("init", "--synthetic")
        self.change(holdout=[["a+" + key, frames] for key, frames in trials.HOLDOUT])
        info = self.cli("run")
        grid = dict(offset=32, rows=2, columns=2, stride=16, tiles={str(n): "." for n in range(256)})
        trace = Path(info["traces"]) / "discovery"
        self.assertEqual(trials.terrain(grid, trace), {"rows": ["..", ".."]})
        grid["tiles"]["121"] = "#"
        with self.assertRaisesRegex(ValueError, "map changes"):
            trials.terrain(grid, trace)
