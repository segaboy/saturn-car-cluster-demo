#!/usr/bin/env python3
"""Build, test and capture the Saturn Car Cluster Demo."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.main import demo
from src.shared import layout
from src.workers.filter import build_filter_worker
from tools.project_paths import discover


GAME = json.loads((ROOT / "game.json").read_text(encoding="utf-8"))
LOCK = json.loads((ROOT / "project.lock.json").read_text(encoding="utf-8"))
DEPENDENCY = LOCK["boothush_dependency"]
PATCH = ROOT / DEPENDENCY["patch"]["path"]


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(command, *, cwd=None, capture=False):
    result = subprocess.run(
        [str(value) for value in command],
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )
    if result.returncode:
        detail = result.stdout.strip() if capture and result.stdout else ""
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(map(str, command))}"
            + (f"\n{detail}" if detail else ""))
    return result.stdout if capture else ""


def configure_paths():
    source, executable, sdk, builds = discover()
    os.environ["BOOTHUSH_SOURCE"] = str(source)
    os.environ["BOOTHUSH_EXE"] = str(executable)
    os.environ["BOOTHUSH_SDK"] = str(sdk)
    os.environ["BOOTHUSH_BUILDS"] = str(builds)
    game_builds = builds / GAME["game_id"]
    game_builds.mkdir(parents=True, exist_ok=True)
    return source, executable, sdk, game_builds


def new_output(game_builds, kind, requested=None, *, create=True):
    if requested:
        output = Path(requested).resolve()
    else:
        output = game_builds / kind / uuid.uuid4().hex
    try:
        output.relative_to(game_builds)
    except ValueError as error:
        raise RuntimeError(
            f"output must remain below BOOTHUSH_BUILDS/{GAME['game_id']}") from error
    if output.exists():
        raise RuntimeError(f"refusing to overwrite existing output {output}")
    if create:
        output.mkdir(parents=True)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
    return output


def verify_engine(source, executable, sdk):
    expected_patch = DEPENDENCY["patch"]["sha256"]
    actual_patch = sha256_file(PATCH)
    if actual_patch != expected_patch:
        raise RuntimeError(
            f"engine patch digest {actual_patch} != locked {expected_patch}")

    head = run(
        ("git", "-C", source, "rev-parse", "HEAD"),
        capture=True).strip()
    if head != DEPENDENCY["base_revision"]:
        raise RuntimeError(
            f"BootHush base is {head}, expected {DEPENDENCY['base_revision']}")

    reverse = subprocess.run(
        ("git", "-C", source, "apply", "--reverse", "--check", str(PATCH)),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if reverse.returncode:
        raise RuntimeError(
            "the locked engine patch is not applied; run tools/prepare_boothush.py")
    if not executable.is_file() or not (sdk / "boothush.py").is_file():
        raise RuntimeError("the selected BootHush runtime or SDK is missing")
    return {
        "base_revision": head,
        "executable": str(executable),
        "executable_sha256": sha256_file(executable),
        "patch_sha256": actual_patch,
        "sdk": str(sdk),
        "sdk_sha256": sha256_file(sdk / "boothush.py"),
    }


def verify_board(executable, temporary):
    validation = json.loads(run((
        executable, "--board-validate", ROOT / "board" / "machine.bhm"),
        capture=True))
    resolved = temporary / "board.lock.json"
    run((
        executable, "--board-resolve", ROOT / "board" / "machine.bhm",
        "--output", resolved), capture=True)
    fresh = json.loads(resolved.read_text(encoding="utf-8"))
    pinned = json.loads(
        (ROOT / "board" / "board.lock.json").read_text(encoding="utf-8"))
    expected = LOCK["board"]["effective_lock_sha256"]
    if (validation["lock_sha256"] != expected
            or fresh["lock_sha256"] != expected
            or pinned["lock_sha256"] != expected):
        raise RuntimeError("the machine resolution drifted from the reviewed board lock")
    return {
        "base_lock_sha256": LOCK["board"]["base_lock_sha256"],
        "effective_lock_sha256": expected,
        "full_board_runnable": validation["summary"]["full_board_runnable"],
        "programmable_processors":
            validation["summary"]["counts"]["programmable_processors"],
    }


def doctor(source, executable, sdk, game_builds):
    project = run((
        sys.executable, "-B", sdk / "project.py", "check", ROOT),
        capture=True).strip()
    engine = verify_engine(source, executable, sdk)
    with tempfile.TemporaryDirectory(dir=game_builds) as temporary:
        board = verify_board(executable, Path(temporary))
    return {
        "board": board,
        "engine": engine,
        "game_id": GAME["game_id"],
        "project_check": json.loads(project),
        "output_root": str(game_builds),
        "status": "ok",
    }


def build(output, source, executable, sdk, game_builds):
    dependency = doctor(source, executable, sdk, game_builds)
    workers = output / "workers"
    workers.mkdir()
    worker_hashes = {}
    for worker_id in range(len(layout.CPU_IDS)):
        binary = build_filter_worker(worker_id)
        path = workers / f"worker-{worker_id}.bin"
        path.write_bytes(binary)
        worker_hashes[layout.CPU_IDS[worker_id]] = sha256_file(path)
    (output / "header.bin").write_bytes(demo.header_bytes())
    (output / "rgb332-expanded.lut").write_bytes(
        layout.expanded_lut_bytes())
    receipt = {
        "board": dependency["board"],
        "build": {
            "source_sha256": {
                "demo.py": sha256_file(ROOT / "src" / "main" / "demo.py"),
                "layout.py": sha256_file(ROOT / "src" / "shared" / "layout.py"),
                "filter.py": sha256_file(ROOT / "src" / "workers" / "filter.py"),
            },
            "worker_code_sha256": worker_hashes,
        },
        "engine": dependency["engine"],
        "game_id": GAME["game_id"],
        "version": GAME["version"],
    }
    (output / "build-receipt.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return receipt


def run_tests(game_builds):
    test_tmp = game_builds / "test-tmp"
    test_tmp.mkdir(parents=True, exist_ok=True)
    os.environ["BOOTHUSH_TEST_TMP"] = str(test_tmp)
    command = (
        sys.executable, "-B", "-m", "unittest",
        "discover", "-s", ROOT / "tests", "-v",
    )
    run(command, cwd=ROOT)
    return {"status": "ok", "test_tmp": str(test_tmp)}


def verify_capture(path):
    path = Path(path).resolve(strict=True)
    receipt = json.loads(
        (path / "capture-receipt.json").read_text(encoding="utf-8"))
    frames = receipt["frames"]
    if receipt.get("schema_version") != "boothush.eight_sh2_car_capture.v4":
        raise RuntimeError("capture receipt schema is not v4")
    if receipt.get("board_lock_sha256") != LOCK["board"]["effective_lock_sha256"]:
        raise RuntimeError("capture used a different board lock")
    if len(frames) != receipt["frame_count"]:
        raise RuntimeError("capture receipt frame count is inconsistent")
    if [frame["frame"] for frame in frames] != list(range(len(frames))):
        raise RuntimeError("capture receipt frames are not sequential")
    if any(frame["guest_frame_ns"] > layout.TARGET_FRAME_NS for frame in frames):
        raise RuntimeError("capture exceeds the 30 fps guest frame budget")
    if any(frame["modeled_fps"] < layout.TARGET_FPS for frame in frames):
        raise RuntimeError("capture falls below the modeled 30 fps rate")
    if any(frame["status"] != "publication_limit" for frame in frames):
        raise RuntimeError("capture did not stop at a guest publication")
    if any(frame["published_frames"] != 1 for frame in frames):
        raise RuntimeError("capture did not produce exactly one publication per job")
    if any(frame["done"] != "01" * 8 for frame in frames):
        raise RuntimeError("capture did not complete all eight worker rows")
    if receipt["video"]:
        video = path / Path(receipt["video"]).name
        if not video.is_file():
            raise RuntimeError("capture receipt refers to a missing video")
        if sha256_file(video) != receipt["video_sha256"]:
            raise RuntimeError("capture video digest does not match the receipt")
    return {
        "frame_count": len(frames),
        "max_guest_frame_ns": max(frame["guest_frame_ns"] for frame in frames),
        "minimum_modeled_fps": min(frame["modeled_fps"] for frame in frames),
        "status": "ok",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="verify the project, engine patch and board pins")
    commands.add_parser("check", help="run the shared BootHush project layout check")
    build_parser = commands.add_parser(
        "build", help="assemble workers and write a reproducible build receipt")
    build_parser.add_argument("--output", type=Path)
    commands.add_parser("test", help="run focused tests including one eight-SH-2 frame")
    capture_parser = commands.add_parser(
        "capture", help="run the eight-SH-2 capture and optional H.264 encode")
    capture_parser.add_argument("--output", type=Path)
    capture_parser.add_argument("--frames", type=int, default=90)
    capture_parser.add_argument("--fps", type=int, default=layout.TARGET_FPS)
    capture_parser.add_argument("--ticks", type=int, default=5000000)
    capture_parser.add_argument("--timeout-ms", type=int, default=60000)
    capture_parser.add_argument("--ffmpeg", type=Path)
    capture_parser.add_argument("--no-video", action="store_true")
    verify_parser = commands.add_parser(
        "verify-capture", help="verify a capture receipt, frame budget and video hash")
    verify_parser.add_argument("capture", type=Path)
    args = parser.parse_args()

    try:
        source, executable, sdk, game_builds = configure_paths()
        if args.command == "doctor":
            print(json.dumps(
                doctor(source, executable, sdk, game_builds),
                indent=2, sort_keys=True))
        elif args.command == "check":
            print(run((
                sys.executable, "-B", sdk / "project.py", "check", ROOT),
                capture=True).strip())
        elif args.command == "build":
            output = new_output(game_builds, "build", args.output)
            print(json.dumps(
                build(output, source, executable, sdk, game_builds),
                indent=2, sort_keys=True))
            print(f"Build output: {output}")
        elif args.command == "test":
            doctor(source, executable, sdk, game_builds)
            print(json.dumps(run_tests(game_builds), indent=2, sort_keys=True))
        elif args.command == "capture":
            if args.frames < 1 or args.frames > 600:
                raise ValueError("--frames must be 1..600")
            if args.fps != layout.TARGET_FPS:
                raise ValueError(f"--fps must remain {layout.TARGET_FPS}")
            doctor(source, executable, sdk, game_builds)
            output = new_output(
                game_builds, "capture", args.output, create=False)
            receipt = demo.run_demo(
                executable, output, frames=args.frames, fps=args.fps,
                ticks=args.ticks, timeout_ms=args.timeout_ms,
                ffmpeg=args.ffmpeg, make_video=not args.no_video)
            print(json.dumps({
                "capture": str(output),
                "frames": receipt["frame_count"],
                "status": "ok",
                "video_sha256": receipt["video_sha256"],
            }, indent=2, sort_keys=True))
        else:
            print(json.dumps(
                verify_capture(args.capture), indent=2, sort_keys=True))
        return 0
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
