# Saturn Car Cluster Demo development

Read `README.md`, `docs/build.md`, `docs/hardware.md` and
`docs/provenance.md`. Preserve
`game.json` identity `org.segaboy.saturn-car-cluster-demo`, the v18 board
pins and the eight-worker memory layout.

Use the game-development guide at BootHush revision
`f521d438c5d39603c2373e26a85c2ae6bc4c7b1b`:
`docs/game-development.md`, `docs/project-layout.md` and
`docs/workspace-AGENTS.md`. The exact local hashes are in
`project.lock.json`.

Keep guest work in `src/workers/`, shared layouts in `src/shared/` and
host-only scene/presentation work in `src/main/`. Do not claim host rendering,
FFmpeg throughput or a synthetic publication is observed guest behavior.
Preserve the independent reference and byte-for-byte PPM check. Keep the
guest at or below 33,333,333 ns.

`minimum_boothush_revision` stays `null` until the required behavior exists in
a retrievable tested engine commit. Change only the reviewed engine patch
and dependency pins together. Keep BootHush source changes outside this
repository; do not vendor unrelated engine or third-party files.

Before changes run `python tools/game.py doctor`. After changes run
`python tools/game.py build`, `python tools/game.py test`, and the documented
90-frame capture when the presentation or engine contract changes. Run the
shared `sdk/project.py check` too. Write every generated build, package,
capture, trace and report below the external
`Builds/org.segaboy.saturn-car-cluster-demo/` directory.

Use original or properly licensed/generated materials only. Update
`assets/manifest.json`, `docs/provenance.md`, tests and player/build docs with
every behavior or rights change. Keep media, credentials, local paths, saves,
captures and generated binaries out of Git. Never publish or push without an
explicit request; a check or build does not authorize remote changes.
