"""Portable discovery for this game's BootHush checkout and external output root."""
import os
from pathlib import Path


def discover():
    values = {}
    for key in ("BOOTHUSH_SOURCE", "BOOTHUSH_EXE", "BOOTHUSH_SDK", "BOOTHUSH_BUILDS"):
        value = os.environ.get(key)
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise ValueError(f"Supply an absolute {key}.")
        values[key] = Path(value).resolve(strict=True)

    source, exe, sdk, builds = (
        values["BOOTHUSH_SOURCE"],
        values["BOOTHUSH_EXE"],
        values["BOOTHUSH_SDK"],
        values["BOOTHUSH_BUILDS"],
    )
    if not (source / ".git").exists():
        raise ValueError("BOOTHUSH_SOURCE must name the patched Git checkout.")
    if not exe.is_file() or not (sdk / "boothush.py").is_file():
        raise ValueError("Check BOOTHUSH_EXE and BOOTHUSH_SDK.")
    if not builds.is_dir():
        raise ValueError("BOOTHUSH_BUILDS must name an existing directory outside Git.")
    if any((path / ".git").exists() for path in (builds, *builds.parents)):
        raise ValueError("Choose BOOTHUSH_BUILDS outside Git.")
    return source, exe, sdk, builds


if __name__ == "__main__":
    for path in discover():
        print(path)
