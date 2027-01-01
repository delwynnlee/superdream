"""Run a local conversion or continue a checkpoint from a persistent Codex session."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from . import pipeline as job


@contextmanager
def exclusive(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (path / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Job already running in another process") from None
        yield


def build(info, target):
    """Compile a disposable project copy so signed projects are never overwritten."""
    if info["status"] != "ready":
        raise ValueError("Finish the conversion before building")
    if sys.platform != "darwin":
        raise RuntimeError("Use an Apple silicon Mac with the Xcode and Metal tools for this step")
    path = Path(info["directory"])
    state = job.read(path / "state.json")
    previous = state.get("build", {})
    if (previous.get("target") == target and previous.get("status") == "compiled"
            and Path(previous["app"]).is_dir() and Path(previous["xcodeproj"]).is_dir()):
        return info
    work = Path(tempfile.mkdtemp(dir=path, prefix=target + "-"))
    project = work / "project"
    shutil.copytree(info["project"], project)
    core = job.ROOT / ".local/mgba-0.10.5"
    if core.is_dir():
        (project / ".local").mkdir()
        (project / ".local/mgba-0.10.5").symlink_to(core, target_is_directory=True)
    xcodeproj = project / "ios/superdream.xcodeproj"
    platform = "iOS Simulator" if target == "simulator" else "iOS"
    products = "Release-iphonesimulator" if target == "simulator" else "Release-iphoneos"
    app = work / "DD/Build/Products" / products / "superdream.app"
    log = work / "build.log"
    result = dict(target=target, status="started", log=str(log), xcodeproj=str(xcodeproj))
    state["build"] = result
    job.write(path / "state.json", state)
    commands = [
        ["bash", "setup", target, "--packages", path.name, "--independent",
         "--name", path.name[:30], "--bundle-id", f"org.example.conversion.{path.name.lower()}"],
        ["xcodebuild", "-project", str(xcodeproj), "-scheme", "superdream",
         "-configuration", "Release", "-destination", f"generic/platform={platform}",
         "-derivedDataPath", str(work / "DD"), "COMPILER_INDEX_STORE_ENABLE=NO",
         "CODE_SIGNING_ALLOWED=NO", "build"],
    ]
    try:
        with log.open("w") as stream:
            for cmd in commands:
                subprocess.run(cmd, check=True, cwd=project, stdout=stream,
                               stderr=subprocess.STDOUT, timeout=2400)
        if not app.is_dir():
            raise RuntimeError("Missing unsigned application")
    except (subprocess.SubprocessError, RuntimeError, OSError) as exc:
        result.update(status="failed")
        job.write(path / "state.json", state)
        raise RuntimeError(f"Xcode step failed. Inspect {log}") from exc
    result.update(status="compiled", app=str(app))
    job.write(path / "state.json", state)
    info["build"] = result
    return info


def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest="action", required=True)
    commands.add_parser("doctor", help="report local prerequisites without changing anything")
    for action, purpose in (
        ("init", "create a plan without running it"), ("run", "complete pending stages"),
        ("step", "run at most one pending stage"), ("status", "inspect verified checkpoints"),
        ("pause", "stop after the current stage"), ("resume", "clear pause and continue"),
        ("build", "compile a ready project in Xcode without signing"),
    ):
        sub = commands.add_parser(action, help=purpose)
        sub.add_argument("name", help="job and Swift module name, e.g. Orchard3D")
        if action in ("run", "init", "step"):
            source = sub.add_mutually_exclusive_group(required=action == "init")
            source.add_argument("--rom", type=Path, help="local .gba file")
            source.add_argument("--sample", dest="mode", action="store_const", const="sample",
                                help="assemble Sunseed and detect a framebuffer marker")
            source.add_argument("--brook", dest="mode", action="store_const", const="brook",
                                help="assemble Brook and decode its RAM grid")
            source.add_argument("--synthetic", dest="mode", action="store_const", const="synthetic",
                                help="test without a ROM")
        if action == "build":
            sub.add_argument("--target", choices=["simulator", "phone"], default="simulator")
    return ap


def execute(args):
    if args.action == "doctor":
        return {"python": sys.version.split()[0], "system": sys.platform,
                "tools": {tool: shutil.which(tool) for tool in
                          ("cc", "c++", "make", "cmake", "clang", "zig", "xcrun", "xcodegen", "xcodebuild")},
                "mgba_source": (job.ROOT / ".local/mgba-0.10.5/CMakeLists.txt").is_file()}
    path = job.directory(args.name)
    if args.action not in ("run", "init", "step") and not (path / "plan.json").is_file():
        raise ValueError("Unknown job")
    if args.action == "pause":
        # Intentionally independent of the run lock. The worker checks between stages.
        (path / "PAUSE").touch()
        return dict(job=args.name, status="pause requested")
    if args.action == "status":
        return job.run(path, status_only=True)
    with exclusive(path):
        if args.action in ("run", "init", "step"):
            mode = "rom" if args.rom else args.mode
            job.initialize(path, mode, args.rom)
        if args.action == "resume":
            (path / "PAUSE").unlink(missing_ok=True)
        if args.action == "build":
            return build(job.run(path, status_only=True), args.target)
        return job.run(path, limit={"init": 0, "step": 1}.get(args.action, 5))


def main():
    args = parser().parse_args()
    os.umask(0o077)
    try:
        result = execute(args)
    except (ValueError, TypeError, KeyError, RuntimeError, OSError, AttributeError,
            OverflowError, subprocess.SubprocessError) as exc:
        failure = {"job": getattr(args, "name", None), "status": "error", "error": str(exc)}
        print(json.dumps(failure), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted. Run again to continue from the last completed stage.", file=sys.stderr)
        return 130
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
