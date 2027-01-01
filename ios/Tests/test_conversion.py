"""Run harness tests in full checkouts and exercise the generated target in Mac CI."""

import os
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


def load_tests(loader, tests, pattern):
    folder = ROOT / "tools/conversion"
    if folder.is_dir():
        tests.addTests(loader.discover(str(folder), pattern="test_*.py", top_level_dir=str(ROOT)))
    return tests


@unittest.skipUnless(sys.platform == "darwin" and os.environ.get("GITHUB_ACTIONS") == "true",
                     "unsigned simulator build runs on the project's Mac CI runner")
class SimulatorBuild(unittest.TestCase):
    def test_brook_target(self):
        from tools.conversion import pipeline
        from tools.conversion.__main__ import build
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "BrookCI"
            path.mkdir()
            pipeline.initialize(path, "brook", None)
            try:
                result = build(pipeline.run(path), "simulator")
            except RuntimeError:
                for log in path.glob("simulator-*/build.log"):
                    print(log.read_text(errors="replace")[-8000:])
                raise
            self.assertEqual(result["build"]["status"], "compiled")
