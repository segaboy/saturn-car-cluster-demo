# Provenance, dependencies and rights

## Origin

This independent game repository extracts the original eight-SH-2 car demo
developed in the BootHush worktree at base revision
`f521d438c5d39603c2373e26a85c2ae6bc4c7b1b`. No primary Boothush checkout is
part of this repository. The engine change set was reviewed and limited to:

- v18 SH-2 cluster aperture/order validation;
- deterministic player publication stopping in the CLI;
- matching Python SDK arguments;
- v18 lock generation and focused engine contract/regression tests;
- CLI reference text for publication stopping.

The reviewed patch is `patches/boothush-saturn-car-v18.patch`, SHA-256
`90050166ab83113163da7f2dec64421609af503ee4b27c34e4b4a85de5f8cb3a`.

## BootHush guide hashes

Rules were read from the recorded base revision:

| File | SHA-256 |
| --- | --- |
| `docs/project-layout.md` | `fe1da4547169e8b4b30cea455d224c5ee60c77b24a74b5a4376fd91bc41459d1` |
| `docs/game-development.md` | `d8cffdd64336d6e909310fc3c6ea0564b0a12feb4fa98d0c571cda1dab0daeb9` |
| `docs/workspace-AGENTS.md` | `a7377539e88b65041b599a2cba005a3953adf7e26d372555723371afddb06385` |
| `docs/project.schema.json` | `80ad57657f74a1c89eabfc3a227539df42d2de245c5ff9797275f2f587170798` |
| `examples/project_paths.py` | `419421ccb6dbb33605f7b03ea112661018a9d4ef051d1e90485423bed97f1abe` |

## Reviewed board inputs

`board/v18.selection.json` and `board/catalog-v18.json` preserve the reviewed
input material used to derive the v18 base. `board/base.lock.json` is the
immutable resolved base and `board/board.lock.json` is the resolved demo
machine. `project.lock.json` records byte and canonical digests. The selection
is not reinterpreted at build time: normal builds validate the committed
machine and resolved lock. Re-derivation happens only as an explicit engine
patch/regeneration step.

## Source and media rights

- The sports-car model, procedural textures, sky, mountain geometry, trail,
  rocks, vegetation, SH-2 program, shared layout, dashboard composition and
  capture logic in this repository are original/generated project material.
- No commercial ROM, firmware, photograph, model, soundtrack, logo, trademark
  artwork or externally downloaded game asset is included.
- `assets/diagnostic_font.py` contains the original 5×7 diagnostic lettering
  from BootHush `scripts/make_diagnostic_font.py` at the recorded revision.
  Copyright (C) 2026 Dean Howell, SPDX `GPL-3.0-or-later`; this copy preserves
  that identifier and is listed in `NOTICE.md`.
- The runtime SDK and `guest_asm.py` remain dependencies of the prepared
  BootHush checkout. They are not vendored in this repository. The engine
  patch is a GPL-3.0-or-later change set.
- Generated PPMs, MP4s, worker binaries, reports and packages are not
  redistributable source inputs and are intentionally kept outside Git.

## Preserved clean qualification

The clean patched Linux build produced and passed all eight focused game
tests, including a real eight-processor publication. The 90-frame capture is
preserved outside Git at
`$BOOTHUSH_BUILDS/org.segaboy.saturn-car-cluster-demo/final-capture`.

- Native and dashboard evidence: 90 PPM files each.
- Maximum guest frame boundary: 31,839,870 ns.
- Minimum modeled rate: 31.40716340864457 fps.
- MP4: H.264/yuv420p, 1280×720, 30/1, 90 frames, 3.0 seconds.
- MP4 SHA-256:
  `36cfd93c836bbe783ec5badcb6600a066ce1449fcf4dc43c4378151394dc0844`.
- Receipt SHA-256:
  `aaab4ec6f018b992f7fcd586d4a2768f120d9627322c10fd37e9e1d8f23abfa0`.

`tools/game.py verify-capture` and FFmpeg stream probing both passed. The
four-angle 0/120/240/356-degree visual inspection remained coherent. H.264
bytes are encoder-version-sensitive; the PPM hashes and receipt are the
lossless evidence.

The repository's own `tools/prepare_boothush.py --build` was also run from a
fresh public BootHush clone. That independent executable and patched SDK
passed the same build, all eight focused tests and a one-frame
31.40716340864457 fps capture. Its exact local digests are recorded under
`tested_prepare_script` in `project.lock.json`; compiler/linker output hashes
are evidence, not cross-platform reproducibility claims.

See `LICENSE` and `NOTICE.md`. The project code and generated assets do not
grant rights in Sega, Saturn, automotive manufacturer or third-party marks;
the demo title is descriptive and this project is not affiliated with those
rightsholders.
