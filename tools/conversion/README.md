# GBA conversion harness

Build a prototype for **one top-down scene** using a local GBA cartridge. The cartridge runs in mGBA. The generated iOS package draws an original 3D board, follows one player and forwards touch controls to the game. A Classic button switches to the original frame. The existing console and game packages stay untouched.

Start with **Brook**. Its source describes a tiny moving square, four tile types and a 6 × 4 grid. The harness knows the grid layout and five test positions. It has to discover the player coordinates. The second example, **Sunseed**, uses an independently detected five-pixel marker on screen. Only the Brook example maps the original terrain.

## Quick start

From the repository root, use Python 3.9+ and a native C compiler. Native captures also require CMake, Make, a C++ compiler and the project's mGBA 0.10.5 source. The examples use an ARM-capable assembler through Xcode on Mac or Clang or Zig on Linux. No Python packages or AI keys are needed.

```sh
python3 -B -m tools.conversion doctor
sh ios/Tools/mgba.sh
python3 -B -m tools.conversion run Brook3D --brook
python3 -B -m tools.conversion run Sunseed3D --sample
```

The existing setup helper downloads the pinned emulator source and checks the archive when the source directory is absent. Reuse an existing trusted checkout for offline work. The first native run builds the recorder in `.local/conversion-host/`. Its compiler output goes to `build.log` there.

For a quick offline smoke test without mGBA or a cartridge use `python3 -B -m tools.conversion run DryRun --synthetic`. It compiles a real C reader and validates a pack against invented frames. The synthetic revision has no playable cartridge.

## Give Codex a persistent task

Open the checkout in a persistent Codex session and give it this goal.

> Follow AGENTS.md. Run Brook3D with --brook, verify all 70 held-out positions, then run Sunseed3D with --sample. Check both graphics packs. Build Brook3D for the simulator if Xcode is available. Fix any harness failures and run the conversion tests. Preserve the local checkpoints and report the paths, evidence and remaining limitations.

For an authorized local cartridge, adapt this goal.

> Follow AGENTS.md. Use job Orchard3D with my local file at /path/to/Game.gba. Reach a playable top-down scene, identify the player, verify two movement trials and produce an isolated project and pack. Record experiments in NOTES.md, respect pauses and stop after three unsuccessful experiments on the same blocker. Report any remaining unknowns.

Codex supplies the reasoning between experiments. The CLI runs bounded stages and exits. It does not start a background agent, manage a subscription or change Codex settings. Resume on the same filesystem. Another checkout will lack the private job data.

## Run your own game

```sh
python3 -B -m tools.conversion init Orchard3D --rom "/path/to/Game.gba"
python3 -B -m tools.conversion step Orchard3D
python3 -B -m tools.conversion status Orchard3D
python3 -B -m tools.conversion run Orchard3D
```

Use a unique Swift module name beginning with an uppercase letter, 2–40 alphanumeric characters. You can combine initialization and execution with `run Orchard3D --rom "/path/to/Game.gba"`. Store the cartridge outside Git. The original file stays in place. The two native trials start fresh, use disposable saves, and skip the same optional boot inputs. No game data is downloaded by the recorder.

| Command | Behaviour |
| --- | --- |
| `init NAME --rom FILE` | Pin the file and exact revision, then create a private plan. |
| `step NAME` | Run the next unfinished stage. |
| `run NAME` | Continue until packaged, paused or blocked. A completed run reuses its results. |
| `status NAME` | Check stage input and output digests, then print JSON and local paths. |
| `pause NAME` | Request a stop at the next stage boundary. |
| `resume NAME` | Remove the pause request and continue. |
| `build NAME` | Make an unsigned simulator build on a Mac. Add `--target phone` for the device SDK. |

After Ctrl-C, use `run` again. Each job has an exclusive writer lock. A stage commits its completed directory and atomically replaces state.json. A changed route invalidates the captures. Editing terrain reuses recordings and reruns generation onward. A failed stage leaves earlier artifacts intact. Exit code 1 means a failure, 2 indicates CLI usage and 130 indicates interruption. Inspect JSON status for pending, paused, blocked or ready.

## Tune the local plan

Edit `.local/conversions/Orchard3D/plan.json` in place. Keep the revision and input mode intact. Re-run the same job. Each trial records from frame zero **after** boot.

- **boot** plays up to 18,000 unrecorded frames. For a title screen try a sequence like `[["idle",180],["start",3],["idle",90]]`, adjusted for this cartridge. The default only waits 12 frames.
- **discovery** and **holdout** are distinct sequences up to 4,096 recorded frames each. Each pair gives buttons and a duration in frames. Use idle, a, b, select, start, right, left, up, down, r or l. Combine buttons with +. Include sustained movement in all four cardinal directions and quiet gaps. Vary the order and duration on the holdout.
- **mapping** defaults to null. Read the ranked evidence before choosing a manual mapping. Automatic discovery considers aligned screen colors and unsigned 8- or 16-bit little-endian EWRAM values with up to two frames of lag. A single pixel or five-pixel cross can serve as a marker. Ambiguous or weak evidence blocks generation.
- **checks** is a list of independent holdout anchors such as `[[0,100,60],[12,100,52]]`. Each entry specifies frame, x and y. Add known positions from an independently observed run or the game's source. Recalculate them when the route changes.
- **terrain** defaults to an illustrative garden. Replace it with your authored rows or a known static EWRAM tile layout. This field is separate from player detection.

A RAM mapping can use an optional scene guard. The following example reads x and y at byte offsets 64 and 80, and only renders 3D when byte 42 equals 7. All offsets are relative to the start of EWRAM. Bounds are inclusive and control placement on the board.

```json
{"kind":"ram","x":64,"y":80,"width":1,"bounds":[0,0,239,159],"guard":[42,7]}
```

A marker mapping uses absolute 240 × 160 screen coordinates. It averages the positions of pixels with the exact red and green bytes inside the bounds, requiring the specified count.

```json
{"kind":"marker","red":255,"green":255,"count":5,"bounds":[75,43,165,117]}
```

For an authored board, use `{"rows":["..*..","..+..","~~+~~","..+#."]}`. Each dimension is 2–32 cells. Use `.` for grass, `#` for blocks, `~` for water, `*` for trees and `+` for paths. For a known byte per cell layout, provide the start offset, dimensions, row stride in bytes and a symbol for each tile ID. Brook uses this layout.

```json
{"offset":0,"columns":6,"rows":4,"stride":6,"tiles":{"0":".","1":"#","2":"~","3":"+"}}
```

Both recordings must yield the same static board. Dynamic maps, menus, NPCs, scrolling cameras and battles need additional title-specific work. Even a strong motion correlation may represent the camera or a cursor. Use independent checks and a scene guard where possible. A missing marker, failed guard or out-of-bounds position falls back to Classic. In-range stale coordinates can still hide a menu. Toggle Classic for unsupported states.

## What a passing run proves

1. **record** drives the host version of the project's emulator with scripted buttons and records EWRAM and the RGBX frame after each step.
2. **analyze** ranks hypotheses on the discovery trial and saves evidence.json with directional matches, lag and diagnostics.
3. **generate** creates an independent Swift package, a C reader, original SceneKit geometry and a scene.json. The controller uses the console's session, save, input and audio interfaces.
4. **verify** compiles the actual generated C reader with the host compiler and compares it against the Python reader on every holdout frame. It checks movement, visibility, expected positions, and static terrain. replay.json includes the observed positions. This checks the data supplied to the scene. Rendering still needs a visual check on Apple hardware.
5. **pack** validates target selection with the existing project generator, exports an isolated source tree, then writes and reopens a data-only `.prismpack` with the repository's pack tool. report.json includes the cartridge revision, mapping, replay counts, pack digest and terrain source.

## Build and check on iPhone

Use the [documented Apple silicon toolchain](../../ios/Console/DISTRIBUTION.md). The native adapter has to be compiled into the app. Installing the pack alone in the stock app cannot add executable code.

```sh
python3 -B -m tools.conversion build Brook3D
python3 -B -m tools.conversion build Brook3D --target phone
```

Each target builds in a separate private copy. The build command reports the unsigned app, Xcode project and build log. Open the phone project, select the superdream scheme, choose your own signing team and bundle identifier, and run on the device. Import Brook.gba, then choose **Enhancements → Import from Files** and pick Brook3D.prismpack. Both paths appear in the status output. Check movement, rotation, switching to Classic, backgrounding, saving and returning from the library. Use only one package per revision in a build.

## Storage and tests

All jobs live under ignored `.local/conversions/`. Raw traces contain private gameplay data. The default pair takes about 54 MiB, plus roughly 34 MiB per project export and any Xcode build products. A maximum-size pair needs over 3 GiB. Repeated experiments preserve old results. Back up work you need and remove retired job directories only when no worker is using them. Do not commit generated products or private data.

```sh
python3 -B -m unittest discover -v tools/conversion
python3 -B tools/check_source.py
```

Tests that require the mGBA source, assembler or CMake skip when unavailable. The full checkout's Mac CI also exercises the generated simulator target. The existing [package guide](../../ios/Packages/README.md) covers reviewing and integrating your own package into a release.
