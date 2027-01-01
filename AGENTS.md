# Working on a Superdream conversion

These directions apply to conversion tasks. For an unrelated change, use the existing project guides.

## Start or resume

Read [the conversion guide](tools/conversion/README.md). Run commands from the checkout root, using the same checkout and machine between sessions. Use the job name in the user's request.

- Run `python3 -B -m tools.conversion doctor`. If native capture is needed and the pinned source is missing, prepare it with `sh ios/Tools/mgba.sh`. The host builds its own probe on demand.
- For a quick end-to-end trial use `python3 -B -m tools.conversion run Brook3D --brook`. For a framebuffer trial use `run Sunseed3D --sample`. A synthetic run only tests the pipeline.
- For a new user-specified game use `python3 -B -m tools.conversion init Orchard3D --rom "/local/path/Game.gba"` with the requested name and supplied local file. Use a distinct name for a different ROM revision.
- For an existing job run `python3 -B -m tools.conversion status NAME`. Read its plan and any local NOTES.md in `.local/conversions/NAME/`. State is tied to this directory. Respect a PAUSE file until the user asks to resume.

## Persistent work loop

1. Use `python3 -B -m tools.conversion step NAME` to complete one pending stage. Check the JSON, then continue automatically. Use `run NAME` for a full pass. A stopped process can rerun the same command. Never spawn recursive Codex sessions.
2. If blocked, read status and evidence.json. Establish whether the game is in a playable scene. Check its supplied source or inspect local numeric observations. Change one hypothesis at a time in plan.json. Try a boot sequence, longer movements with clean releases, or a route away from walls. For competing mappings use independent evidence, such as known coordinates or source declarations. Keep an independent holdout route. Never relax assertions, fabricate checkpoints or force the top candidate to pass.
3. Record the tested change, evidence, remaining uncertainty and next experiment in local NOTES.md. If a change fails, use the evidence to select the next one. Stop at the user's budget, an explicit pause, missing inputs, or a blocker that requires new information. Avoid retrying an unchanged failure.
4. For a ready job check report.json, replay.json and the archive. On a configured Mac run `python3 -B -m tools.conversion build NAME` for an unsigned simulator compile. Review the build log on failure and fix the generator or source template. Re-run the tests and affected stages. Never edit the hashed stage outputs to fix the generator.
5. Report verified motion, terrain provenance, known gaps, archive and project paths, and exactly which platform checks ran. Stop when the requested scope passes. A ready job covers one player in a static scene. It does not establish full game coverage or visual parity.

## Boundaries

Use original fixtures or user-supplied inputs. Keep ROMs, saves, art, RAM, frame buffers, local paths, traces, signing credentials and generated products out of Git and review attachments. Never fetch game content. Use disposable saves and the read-only observation API. Keep Classic available in unsupported states.

Run `python3 -B -m unittest discover -v tools/conversion` after code changes. Review skipped tests. Follow [the package guide](ios/Packages/README.md) and [contributing guide](CONTRIBUTING.md) before promoting any source. Keep FILE_LICENSES.json current and run `python3 -B tools/check_source.py` on the reviewed, staged paths. Leave signing, publishing and changes to the default branch to separate instructions.
