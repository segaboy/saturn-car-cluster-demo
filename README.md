# Saturn Car Cluster Demo

An original, deterministic BootHush development demo: eight virtual
HD6417604-class SH-2 workers filter a 252-quad sports car on a procedural
alpine summit. The result is a 320×240 RGB332 guest publication presented in
a 1280×720 dashboard capture with live instruction and memory evidence.
No original game media, firmware, ROM or external emulator is required.

This is a **custom virtual board**, not a stock Saturn. The demo models eight
SH-2 processors sharing Saturn Work RAM at instruction boundaries. It does not
claim cycle-accurate contention, electrical compatibility, VDP behavior or
physical hardware performance.

## Guest and host responsibilities

The guest source in `src/workers/filter.py` runs on all eight SH-2 instances.
Each worker owns rows, copies its native background, performs the fixed 3×3
RGB332 bilinear/four-sample filter in the 200×140 car region, writes
counters/completion bytes and lets worker 0 publish. The frame must finish
within the modeled 33,333,333 ns budget.

The host source in `src/main/demo.py` assembles that guest code, generates
the original scene and assets, projects/rasterizes the camera view, provides
the independent reference calculation and composes the dashboard. Host scene
generation is deliberately outside the guest SH-2 performance claim.
`src/shared/layout.py` is the single shared memory/image layout.

## Required dependency

The tested v18 engine behavior is not yet in a retrievable BootHush commit.
`minimum_boothush_revision` is therefore `null`. The repository records public
base revision `f521d438c5d39603c2373e26a85c2ae6bc4c7b1b` and reviewed patch
`patches/boothush-saturn-car-v18.patch`. The patch adds the v18 eight-SH-2
cluster contract and deterministic publication stop without copying the rest
of BootHush into this repository.

Prepare and optionally build that dependency in an external directory:

```sh
python3 -B tools/prepare_boothush.py \
  "$HOME/Builds/org.segaboy.saturn-car-cluster-demo/boothush" --build
```

On Windows PowerShell:

```powershell
python -B tools/prepare_boothush.py `
  C:\Repos\Builds\org.segaboy.saturn-car-cluster-demo\boothush --build
```

The command refuses unrelated dirty files, prints the selected executable and
SDK, verifies the patch SHA-256 and regenerates the v18 base lock. Equivalent
manual build commands and their evidence are in [docs/build.md](docs/build.md).

## Configure and check

Point every command at the same prepared checkout and an external build root.
For example, on Linux or WSL:

```sh
export BOOTHUSH_SOURCE="$HOME/Builds/org.segaboy.saturn-car-cluster-demo/boothush"
export BOOTHUSH_EXE="$BOOTHUSH_SOURCE/out/saturn-car-cluster/boothush"
export BOOTHUSH_SDK="$BOOTHUSH_SOURCE/sdk"
export BOOTHUSH_BUILDS="$HOME/Builds"

python3 -B tools/game.py doctor
python3 -B tools/game.py check
```

PowerShell uses the same variable names with the Windows executable path.
`doctor` verifies the base Git ID, reverse applicability of the patch, the
runtime/SDK presence, both board lock hashes, and the shared
`sdk/project.py check`.

## Build, test and capture

All generated output is created below
`$BOOTHUSH_BUILDS/org.segaboy.saturn-car-cluster-demo/`, never in this Git
checkout. Each explicit output must be new.

```sh
python3 -B tools/game.py build
python3 -B tools/game.py test
python3 -B tools/game.py capture \
  --output "$BOOTHUSH_BUILDS/org.segaboy.saturn-car-cluster-demo/final-capture" \
  --frames 90 --fps 30
```

MP4 encoding needs FFmpeg with H.264/libx264. Add `--ffmpeg /absolute/path` when
it is not on `PATH`, or use `--no-video` for lossless PPM evidence. The final
capture directory contains `eight-sh2-car-demo.mp4`, native 320×240 PPMs,
1280×720 dashboard PPMs, all guest evidence and `capture-receipt.json`.

Verify a completed capture without rerunning it:

```sh
python3 -B tools/game.py verify-capture \
  "$BOOTHUSH_BUILDS/org.segaboy.saturn-car-cluster-demo/final-capture"
```

The test command covers RGB332 rounding, deterministic textures/scene data,
near-plane clipping and depth, the 252-quad materials, worker size, one real
eight-processor publication and byte-for-byte comparison with the independent
reference. The verified modeled target is 31.839870 ms per frame, or
31.407163 modeled fps.

## Repository map

- `game.json`, `project.lock.json`: BootHush discovery, identity and pins.
- `board/`: selected machine, reviewed v18 input catalog/selection/base lock
  and resolved board lock.
- `src/shared/layout.py`: shared RAM offsets, frame geometry and RGB332
  reference math.
- `src/workers/filter.py`: all eight identical SH-2 worker programs.
- `src/main/demo.py`: original procedural scene, renderer, dashboard and
  deterministic capture.
- `assets/`: original generated-art manifest and the copied diagnostic glyph
  data used by the dashboard.
- `patches/`: the only copied engine change set required by the demo.
- `docs/`: hardware, build and provenance contracts.

See [docs/hardware.md](docs/hardware.md) for what is physically modeled and
what is not, and [docs/provenance.md](docs/provenance.md) for exact hashes and
rights. This repository contains no capture, video, package, save, private
media, credential or generated report.
