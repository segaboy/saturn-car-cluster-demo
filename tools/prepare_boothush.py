#!/usr/bin/env python3
"""Prepare the pinned BootHush base plus the reviewed Saturn-car engine patch."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "project.lock.json").read_text(encoding="utf-8"))
DEPENDENCY = LOCK["boothush_dependency"]
PATCH = ROOT / "patches" / DEPENDENCY["patch"]["path"].split("/")[-1]


def run(command, *, cwd=None, capture=False):
    result = subprocess.run(
        [str(value) for value in command],
        cwd=cwd,
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )
    if result.returncode:
        detail = result.stdout.strip() if capture and result.stdout else ""
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(map(str, command))}"
            + (f"\n{detail}" if detail else ""))
    return result.stdout.strip() if capture else ""


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prepare(destination, repository):
    destination = destination.resolve()
    if destination.exists():
        if not destination.is_dir() or not (destination / ".git").exists():
            raise RuntimeError("destination exists but is not a Git checkout")
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        run(("git", "clone", "--quiet", "--no-checkout", repository, destination))
        run(("git", "checkout", "--quiet", "--detach",
             DEPENDENCY["base_revision"]), cwd=destination)

    head = run(("git", "rev-parse", "HEAD"), cwd=destination, capture=True)
    if head != DEPENDENCY["base_revision"]:
        raise RuntimeError(
            f"expected BootHush {DEPENDENCY['base_revision']}, found {head}")

    patch_hash = sha256(PATCH)
    if patch_hash != DEPENDENCY["patch"]["sha256"]:
        raise RuntimeError(
            f"patch digest {patch_hash} does not match the project lock")

    reverse = subprocess.run(
        ("git", "apply", "--reverse", "--check", str(PATCH)),
        cwd=destination, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if reverse.returncode == 0:
        state = "already-applied"
    else:
        status = run(("git", "status", "--porcelain"), cwd=destination, capture=True)
        if status:
            raise RuntimeError(
                "refusing to apply the engine patch over unrelated dirty files")
        run(("git", "apply", PATCH), cwd=destination)
        state = "applied"
    return destination, state


def build(destination):
    if sys.platform == "win32":
        build_dir = destination / "out" / "saturn-car-cluster"
        run((
            "cmake", "-S", destination, "-B", build_dir,
            "-DBOOTHUSH_GUEST_ONLY=ON", "-DCMAKE_BUILD_TYPE=Release"))
        run((
            "cmake", "--build", build_dir, "--config", "Release",
            "--target", "boothush"))
        candidates = list(build_dir.rglob("boothush.exe"))
    else:
        build_dir = destination / "out" / "saturn-car-cluster"
        run((
            "make", "-f", "Makefile.linux", "-j4",
            "BOOTHUSH_GUEST_ONLY=ON", f"OUT={build_dir.relative_to(destination)}",
            "all"), cwd=destination)
        candidates = list(build_dir.glob("boothush"))
    if len(candidates) != 1:
        raise RuntimeError(
            f"expected one built BootHush executable under {build_dir}, "
            f"found {len(candidates)}")
    executable = candidates[0]
    run((
        sys.executable, "-B",
        destination / "scripts" / "generate_idea0002_v18.py",
        "--boothush", executable))
    return executable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--repository", default="https://github.com/segaboy/boothush.git")
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    try:
        destination, state = prepare(args.destination, args.repository)
        result = {
            "base_revision": DEPENDENCY["base_revision"],
            "destination": str(destination),
            "patch_sha256": DEPENDENCY["patch"]["sha256"],
            "patch_state": state,
        }
        if args.build:
            result["boothush_exe"] = str(build(destination))
            result["boothush_sdk"] = str(destination / "sdk")
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
