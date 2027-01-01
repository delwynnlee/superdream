"""One private conversion job. A stage is visible only after its outputs are complete."""

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from ios.Console import build
from ios.Tools import prism_pack
from ios.Packages.Grove import fixture
from . import adapter, capture, examples, observe, trials

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HOME = ROOT / ".local" / "conversions"
STAGES = ("record", "analyze", "generate", "verify", "pack")
EXPORT = ("setup", "LICENSE", "DEPENDENCY_NOTICES.md", "THIRD_PARTY_NOTICES.md")
SAMPLE = "a3a4f2622911c92a6205336ffcbb578005060fe7"


def write(path, data):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        json.dump(data, f, indent=2, sort_keys=True, allow_nan=False)
        f.write("\n")
    os.replace(f.name, path)


def read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 2**21:
        raise ValueError(f"Invalid local file {path.name}")
    return json.loads(path.read_bytes())


def stamp(*paths):
    """Hash file paths, boundaries and content. Don't follow links in job outputs."""
    h = hashlib.sha256()
    for path in paths:
        for item in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if item.is_symlink():
                raise ValueError(f"Unexpected symlink in {path.name}")
            if item.is_dir() or "__pycache__" in item.parts or item.name == ".DS_Store":
                continue
            if not item.is_file():
                raise ValueError(f"Expected regular file {item.name}")
            h.update(str(item.relative_to(path) if path.is_dir() else item.name).encode() + b"\0")
            h.update(hashlib.sha256(item.read_bytes()).digest())
    return h.hexdigest()


def revision(path):
    if (path.suffix.lower() != ".gba" or not path.is_file()
            or not 192 <= path.stat().st_size <= 32 * 1024**2):
        raise ValueError("Expected an uncompressed .gba cartridge (192 bytes to 32 MiB)")
    return hashlib.sha1(path.read_bytes()).hexdigest()


def directory(name):
    if (not re.fullmatch("[A-Z][A-Za-z0-9]{1,39}", name) or "superdream" in name.lower() or name in {
            "Swift", "UIKit", "Foundation", "SceneKit", "Driver", "MetalCore", "Meadow",
            "CryptoKit", "AVFAudio", "QuartzCore", "CoreGraphics", "PlatformKit",
            "CartridgeUI", "Grove", "Emerald", "CartridgeCore", "ModelImport"}):
        raise ValueError("Choose a distinct module name like Orchard3D, 2–40 alphanumerics")
    path = HOME / name
    if path.resolve() != path:
        raise ValueError("Job directories must be local, unlinked paths")
    return path


def initialize(path, mode, rom):
    """An existing job never silently switches cartridges."""
    plan_file = path / "plan.json"
    if plan_file.exists():
        plan = read(plan_file)
        if mode and (mode != plan["mode"] or (rom and str(rom.resolve()) != plan["rom"])):
            raise ValueError("This job has a different input. Use a new name.")
        return
    if not mode:
        raise ValueError("New job needs --brook, --sample, --synthetic or --rom FILE")
    if mode in ("sample", "brook"):
        rom = path / ("Sunseed.gba" if mode == "sample" else "Brook.gba")
        data = fixture.cartridge() if mode == "sample" else examples.brook()
        if mode == "sample" and hashlib.sha1(data).hexdigest() != SAMPLE:
            raise ValueError("Unexpected Sunseed assembly. Check your ARM assembler.")
        if not rom.exists():
            with rom.open("xb") as stream:
                stream.write(data)
        if rom.is_symlink() or rom.read_bytes() != data:
            raise ValueError("Existing cartridge differs from the bundled sample")
    digest = revision(rom) if rom else hashlib.sha1(b"synthetic motion fixture v1").hexdigest()
    plan = dict(mode=mode, rom=str(rom.resolve()) if rom else None, revision=digest,
                boot=[] if mode == "synthetic" else [["idle", 12]],
                discovery=trials.DISCOVERY, holdout=trials.HOLDOUT,
                mapping=None, terrain=trials.GARDEN, checks=[])
    if mode in ("sample", "synthetic"):
        plan["checks"] = [[0, 120, 80], [12, 120, 72], [28, 109, 72], [69, 123, 85]]
    if mode == "brook":
        plan["terrain"] = dict(offset=0, columns=6, rows=4, stride=6,
                               tiles={"0": ".", "1": "#", "2": "~", "3": "+"})
        plan["checks"] = [[0, 100, 60], [12, 100, 52], [28, 89, 52],
                          [45, 89, 65], [69, 103, 65]]
    write(plan_file, plan)


def load_plan(path):
    plan = read(path / "plan.json")
    if set(plan) != {"mode", "rom", "revision", "boot", "discovery", "holdout",
                     "mapping", "terrain", "checks"}:
        raise ValueError("Unknown or missing plan fields. See tools/conversion/README.md")
    if plan["mode"] not in ("rom", "sample", "brook", "synthetic"):
        raise ValueError("Unknown input mode")
    if plan["mode"] != "synthetic":
        if revision(Path(plan["rom"])) != plan["revision"]:
            raise ValueError("Cartridge changed. Restore it or start a new job.")
        if plan["mode"] == "sample" and plan["revision"] != SAMPLE:
            raise ValueError("Unexpected sample revision")
    elif plan["rom"] is not None or plan["boot"]:
        raise ValueError("Synthetic mode has no cartridge or boot phase")
    if plan["mapping"] is not None:
        observe.validate(plan["mapping"])
    trials.expand(plan["boot"], 18000)
    routes = [trials.expand(plan[key]) for key in ("discovery", "holdout")]
    if routes[0] == routes[1] or not all(routes):
        raise ValueError("Supply two distinct, non-empty movement trials")
    return plan


def signatures(plan):
    # A change to the route invalidates the capture. A terrain edit can reuse it.
    fields = ("mode", "rom", "revision", "boot", "discovery", "holdout")
    common = stamp(Path(__file__), HERE / "trials.py")
    return {
        "record": [common, [plan[k] for k in fields],
                   stamp(HERE / "capture.py", HERE / "probe.c", ROOT / "ios/Platform/Core")],
        "analyze": stamp(HERE / "observe.py"),
        "generate": [plan["mapping"], plan["terrain"], stamp(HERE / "templates", HERE / "adapter.py")],
        "verify": plan["checks"],
        "pack": stamp(ROOT / "ios/Console", ROOT / "ios/Rendering", ROOT / "ios/Platform",
                      ROOT / "ios/Tools", ROOT / "ios/Tests", *(ROOT / src for src in EXPORT)),
    }


def record(dest, name, plan, data):
    for key in ("discovery", "holdout"):
        schedule = trials.expand(plan[key])
        if plan["mode"] == "synthetic":
            trials.synthetic(schedule, dest / key)
        else:
            capture.record(Path(plan["rom"]), schedule, dest / key,
                           boot=trials.expand(plan["boot"], 18000))
            if revision(Path(plan["rom"])) != plan["revision"]:
                raise ValueError("Cartridge changed during capture")


def analyze(dest, name, plan, data):
    result = observe.analyze(data["record"] / "discovery")
    write(dest / "evidence.json", result)


def generate(dest, name, plan, data):
    evidence = read(data["analyze"] / "evidence.json")
    mapping = plan["mapping"] or evidence["mapping"]
    if not mapping:
        raise ValueError("No unique player position. Inspect evidence.json, adjust boot or "
                         "movement in plan.json, or supply an independently confirmed mapping.")
    observe.validate(mapping)
    grid = trials.terrain(plan["terrain"], data["record"] / "discovery")
    write(dest / "mapping.json", mapping)
    adapter.generate(dest / name, dest / "assets", name, plan["revision"], mapping, grid)


def verify(dest, name, plan, data):
    generated = data["generate"]
    holdout = data["record"] / "holdout"
    grid = trials.terrain(plan["terrain"], holdout)
    if grid["rows"] != read(generated / "assets/scene.json")["rows"]:
        raise ValueError("The two trials observed different maps")
    report = trials.verify(generated / name, name, read(generated / "mapping.json"),
                           holdout, trials.expand(plan["holdout"]), plan["checks"],
                           automatic=plan["mapping"] is None)
    write(dest / "replay.json", report)


def pack(dest, name, plan, data):
    # Export a standalone, isolated checkout. Leave the developer's Xcode project alone.
    project = dest / "project"
    ios = project / "ios"
    build.export(ios, classic=True)
    for style in ("MetalCore", "Meadow"):
        for source in build.rendering(style):
            target = ios / source
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / "ios" / source, target)
    for source in EXPORT:
        shutil.copy2(ROOT / source, project / source)
    shutil.copytree(data["generate"] / name, ios / "Packages" / name)
    # Exercise the real target membership checks, bridge, registry and dependency graph.
    original = build.IOS
    try:
        build.IOS = ios
        selected = build.select(packages=[name])
        brand = build.branding(independent=True, name=name[:30],
                               bundle_id=f"org.example.conversion.{name.lower()}")
        build.spec(packages=[name], brand=brand)
        (dest / "registry.swift").write_text(build.registry(selected))
    finally:
        build.IOS = original
    archive = dest / (name + ".prismpack")
    index, _, digest = prism_pack.build("base", data["generate"] / "assets", archive, plan["revision"])
    checked, _, actual = prism_pack.inspect(archive)
    if index != checked or actual != digest or checked["revision"] != plan["revision"]:
        raise ValueError("Pack round-trip mismatch")
    replay = read(data["verify"] / "replay.json")
    replay.pop("positions")
    write(dest / "report.json", dict(name=name, mode=plan["mode"], revision=plan["revision"],
          mapping=read(data["generate"] / "mapping.json"), replay=replay, archive_sha256=digest,
          generation=index["generation"], terrain="literal" if
          set(plan["terrain"]) == {"rows"} else "EWRAM", scope="One top-down scene and player position"))


ACTIONS = dict(record=record, analyze=analyze, generate=generate, verify=verify, pack=pack)


def progress(path, state, config):
    """Validate the completed prefix before consuming it, including after a crash."""
    data = {}
    for key in STAGES:
        item = state["completed"].get(key)
        if not item or item["inputs"] != config[key]:
            break
        folder = path / item["folder"]
        if (folder.parent != path or not folder.name.startswith(key + "-") or
                folder.is_symlink() or not folder.is_dir() or stamp(folder) != item["digest"]):
            break
        data[key] = folder
    return data


def config_token(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()


def run(path, limit=5, status_only=False):
    state_file = path / "state.json"
    state = read(state_file) if state_file.exists() else {"completed": {}}
    plan = load_plan(path)
    config = signatures(plan)
    data = progress(path, state, config)
    state["completed"] = {key: state["completed"][key] for key in data}
    pending = STAGES[len(data):]
    if not status_only and not (path / "PAUSE").exists():
        state.pop("error", None)
        state.pop("failed_inputs", None)
        if pending:
            state.pop("build", None)
        write(state_file, state)
        for key in pending[:limit]:
            if (path / "PAUSE").exists():
                break
            # A failed stage never replaces the last successful output directory.
            with tempfile.TemporaryDirectory(dir=path, prefix=".work-") as temp:
                folder = Path(temp) / "output"
                folder.mkdir()
                try:
                    ACTIONS[key](folder, path.name, plan, data)
                    digest = stamp(folder)
                    if read(path / "plan.json") != plan:
                        raise ValueError("Plan changed during this run. Resume with the new inputs.")
                except Exception as exc:
                    state["error"] = f"{key}: {exc}"
                    state["failed_inputs"] = config_token(plan)
                    write(state_file, state)
                    raise
                result = path / (key + "-" + Path(temp).name[6:])
                folder.rename(result)
                state["completed"][key] = dict(folder=result.name, inputs=config[key], digest=digest)
                write(state_file, state)
                data[key] = result
    return summary(path, plan, state, data)


def summary(path, plan, state, data):
    next_stage = STAGES[len(data)] if len(data) < len(STAGES) else None
    status = "ready" if not next_stage else "pending"
    if state.get("error") and next_stage and state.get("failed_inputs") == config_token(plan):
        status = "blocked"
    if (path / "PAUSE").exists():
        status = "paused"
    info = dict(job=path.name, mode=plan["mode"], status=status, next=next_stage,
                completed=list(data), directory=str(path))
    if status == "blocked":
        info["error"] = state["error"]
    if plan["mode"] in ("sample", "brook"):
        info["cartridge"] = plan["rom"]
    if "record" in data:
        info["traces"] = str(data["record"])
    if "analyze" in data:
        info["evidence"] = str(data["analyze"] / "evidence.json")
    if "verify" in data:
        info["replay"] = str(data["verify"] / "replay.json")
    if "pack" in data:
        dest = data["pack"]
        info.update(archive=str(dest / (path.name + ".prismpack")), project=str(dest / "project"),
                    report=read(dest / "report.json"), build=state.get("build"))
    return info
