"""Replay controller inputs through superdream's pinned mGBA host driver."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / ".local" / "conversion-host"
MAX_FRAMES = 4096
MAX_BOOT = 18000
RAM_BYTES = 256 * 1024
VIDEO_BYTES = 240 * 160 * 4

# Keep the host build separate from iOS, with the same mCore ABI as its static library.
PROJECT = """cmake_minimum_required(VERSION 3.5)
project(SuperdreamProbe C CXX)
set(LIBMGBA_ONLY ON)
set(M_CORE_GB OFF)
add_subdirectory("${ROOT}/.local/mgba-0.10.5" core EXCLUDE_FROM_ALL)
find_package(Threads REQUIRED)
add_executable(probe "${ROOT}/tools/conversion/probe.c")
target_include_directories(probe PRIVATE "${ROOT}/ios/Platform/Core")
target_compile_definitions(probe PRIVATE $<TARGET_PROPERTY:mgba,COMPILE_DEFINITIONS>)
target_link_libraries(probe PRIVATE mgba Threads::Threads)
set_property(TARGET probe PROPERTY C_STANDARD 11)
"""


def build() -> Path:
    """Incrementally compile the host probe. No implicit network access."""
    if not (ROOT / ".local/mgba-0.10.5/CMakeLists.txt").is_file():
        raise RuntimeError("Prepare mGBA with sh ios/Tools/mgba.sh first")
    if not shutil.which("cmake"):
        raise RuntimeError("Install CMake, Make and a C/C++ toolchain for native capture")
    BUILD.mkdir(parents=True, exist_ok=True)
    with (BUILD / "build.log").open("a+") as log:
        fcntl.flock(log, fcntl.LOCK_EX)
        log.truncate(0)
        (BUILD / "CMakeLists.txt").write_text(PROJECT, encoding="utf-8")
        try:
            for command in (
                ["cmake", "-S", ".", "-B", "out", "-G", "Unix Makefiles",
                 "-DCMAKE_POLICY_VERSION_MINIMUM=3.5", "-DCMAKE_BUILD_TYPE=Release",
                 f"-DROOT={ROOT}"],
                ["cmake", "--build", "out", "--target", "probe", "--parallel", "4"],
            ):
                subprocess.run(command, check=True, cwd=BUILD, stdout=log,
                               stderr=subprocess.STDOUT, timeout=600)
        except (subprocess.SubprocessError, OSError) as exc:
            raise RuntimeError(f"Host probe build failed. See {BUILD / 'build.log'}") from exc
    return BUILD / "out" / "probe"


def record(rom: Path, schedule: list[int], destination: Path, *,
           boot: Optional[list[int]] = None) -> None:
    """Play boot inputs, then record post-step GBA EWRAM and RGBX atomically."""
    if boot is None:
        boot = []
    if len(boot) > MAX_BOOT or any(type(key) is not int or not 0 <= key <= 1023 for key in boot):
        raise ValueError(f"Expected at most {MAX_BOOT} ten-bit boot inputs")
    if not 1 <= len(schedule) <= MAX_FRAMES or any(
            type(key) is not int or not 0 <= key <= 1023 for key in schedule):
        raise ValueError(f"Expected 1–{MAX_FRAMES} ten-bit GBA key masks")
    rom = rom.resolve(strict=True)
    if not rom.is_file() or not 192 <= rom.stat().st_size <= 32 * 1024 * 1024:
        raise ValueError("Expected a raw GBA cartridge file")
    if destination.is_symlink() or (destination.exists() and any(destination.iterdir())):
        raise FileExistsError("Capture requires a new or empty directory")
    destination.parent.mkdir(parents=True, exist_ok=True)
    probe = build()
    if shutil.disk_usage(destination.parent).free < len(schedule) * (RAM_BYTES + VIDEO_BYTES + 8192):
        raise OSError("Not enough space for frame capture")
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".record-") as tmp:
        work = Path(tmp) / "trace"
        work.mkdir(mode=0o700)
        try:
            subprocess.run([str(probe), str(rom)], cwd=work, check=True, timeout=300,
                           env={**os.environ, "TZ": "UTC"}, capture_output=True, text=True,
                           input="".join(f"{key}\n" for key in [len(boot), *boot, *schedule]))
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(exc.stderr.strip() or "mGBA probe failed") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Frame capture timed out") from exc
        (work / "scratch.sav").unlink(missing_ok=True)
        with (work / "frames.jsonl").open("x", encoding="utf-8") as manifest:
            for i, keys in enumerate(schedule):
                ram, rgba = f"{i:06d}.ram", f"{i:06d}.rgba"
                if (work / ram).stat().st_size != RAM_BYTES or (work / rgba).stat().st_size != VIDEO_BYTES:
                    raise RuntimeError(f"Incomplete recording at frame {i}")
                print(json.dumps(dict(frame=i, keys=keys, ewram=ram, rgba=rgba)), file=manifest)
        work.replace(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", required=True, help="prepare the native host")
    parser.parse_args()
    try:
        print(build())
    except (RuntimeError, OSError) as error:
        sys.exit(str(error))
