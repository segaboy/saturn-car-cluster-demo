# Build, test and capture

## Clean dependency preparation

`tools/prepare_boothush.py` is the supported dependency entry point. It reads
the base, patch path and patch SHA-256 from `project.lock.json`. It refuses an
existing non-Git directory, a different base revision, an already-dirty
checkout with unrelated changes and a mismatching patch.

```sh
python3 -B tools/prepare_boothush.py /path/outside/the/repo/boothush --build
```

On Linux, `--build` runs:

```sh
make -f Makefile.linux -j4 BOOTHUSH_GUEST_ONLY=ON \
  OUT=out/saturn-car-cluster all
python3 -B scripts/generate_idea0002_v18.py \
  --boothush out/saturn-car-cluster/boothush
```

On Windows it configures and builds the `boothush` CMake target in
`out/saturn-car-cluster` with `BOOTHUSH_GUEST_ONLY=ON`, then runs the same v18
generator. The original clean qualification used:

```sh
make -f Makefile.linux -j4 BOOTHUSH_GUEST_ONLY=ON \
  OUT=out/linux-sh2 all board-api
python3 -B scripts/generate_idea0002_v18.py \
  --boothush out/linux-sh2/boothush
```

The resulting v18 canonical lock must be
`5fc0c48181e73b6df87995b4cf8775822123087939ff4d2e3d3a6aeb0111035c`.

## Project environment

Set all four absolute variables to the same dependency and external build
root. Do not point `BOOTHUSH_BUILDS` inside either Git repository.

```sh
export BOOTHUSH_SOURCE=/absolute/path/to/patched/boothush
export BOOTHUSH_EXE="$BOOTHUSH_SOURCE/out/saturn-car-cluster/boothush"
export BOOTHUSH_SDK="$BOOTHUSH_SOURCE/sdk"
export BOOTHUSH_BUILDS=/absolute/path/to/Builds
```

`tools/game.py doctor` runs:

1. `sdk/project.py check` on this repository.
2. Git-ID and `git apply --reverse --check` verification for the locked patch.
3. Patch, executable and SDK SHA-256 calculation.
4. Machine validation and a fresh resolution compared with the committed
   effective board hash.

`minimum_boothush_revision` remains `null` because patch availability in a
retrievable engine commit has not yet been established. The doctor reports
the exact local runtime hashes instead of claiming an upstream release.

## Commands

```sh
python3 -B tools/game.py doctor
python3 -B tools/game.py check
python3 -B tools/game.py build
python3 -B tools/game.py test
python3 -B tools/game.py capture --frames 90 --fps 30
```

The build command generates all eight SH-2 binaries, the frame header and
RGB332 LUT and writes `build-receipt.json` in a fresh external UUID directory.
The test command runs the focused unittest suite, including a complete
publication and byte reference check, with temporary evidence below
`Builds/org.segaboy.saturn-car-cluster-demo/test-tmp/`.

For the reproducible preservation capture, use a fresh named directory:

```sh
python3 -B tools/game.py capture \
  --output "$BOOTHUSH_BUILDS/org.segaboy.saturn-car-cluster-demo/final-capture" \
  --frames 90 --fps 30
```

The output must not exist. Use `--no-video` to omit FFmpeg, or pass
`--ffmpeg` to an absolute executable with libx264. Verify it afterward:

```sh
python3 -B tools/game.py verify-capture \
  "$BOOTHUSH_BUILDS/org.segaboy.saturn-car-cluster-demo/final-capture"
```

## Acceptance checks

A valid run has 90 sequential frame records, eight completion bytes on every
record, status `publication_limit`, one publication and at most 33,333,333 ns
per frame. The video is 1280×720 H.264/yuv420p at 30 fps and exactly 90
frames. The PPMs and `capture-receipt.json` are the lossless evidence;
H.264 bytes may vary with FFmpeg/libx264 versions.
