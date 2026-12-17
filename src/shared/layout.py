"""Shared memory, image and CPU layout for the eight-SH-2 demo."""
import hashlib
from pathlib import Path
import struct


ROOT = Path(__file__).resolve().parents[2]
BOARD = ROOT / "board" / "machine.bhm"
RAM_ID = "saturn.work_ram_high_1m"
CPU_IDS = (
    "saturn.cpu_sh2_master",
    "saturn.cpu_sh2_slave",
    "board.saturn_sh2_cpu_2",
    "board.saturn_sh2_cpu_3",
    "board.saturn_sh2_cpu_4",
    "board.saturn_sh2_cpu_5",
    "board.saturn_sh2_cpu_6",
    "board.saturn_sh2_cpu_7",
)

RAM_BASE = 0x06000000
RAM_SIZE = 1 << 20
CODE_STRIDE = 0x4000
HEADER_OFFSET = 0x020000
LUT_OFFSET = 0x022000
BACKGROUND_OFFSET = 0x023000
SOURCE_OFFSET = 0x040000
FRAME_OFFSET = 0x090000
DONE_OFFSET = HEADER_OFFSET + 0x40
COUNTERS_OFFSET = HEADER_OFFSET + 0x60
PLAYER_PORT = 0x25000000

FRAME_W, FRAME_H = 320, 240
SOURCE_W, SOURCE_H = 640, 480
FILTER_X, FILTER_Y = 60, 50
FILTER_W, FILTER_H = 200, 140
FILTER_END = FILTER_Y + FILTER_H
VIDEO_W, VIDEO_H = 1280, 720
VIEWPORT_W, VIEWPORT_H = 960, 720
TARGET_FPS = 30
TARGET_FRAME_NS = 1_000_000_000 // TARGET_FPS


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rgb332(red, green, blue):
    return ((red & 0xE0) | ((green & 0xE0) >> 3) | (blue >> 6))


def rgb332_to_rgb888(pixel):
    return bytes((
        (pixel >> 5) * 255 // 7,
        ((pixel >> 2) & 7) * 255 // 7,
        (pixel & 3) * 85,
    ))


def rgb332_channels(pixel):
    return pixel >> 5, (pixel >> 2) & 7, pixel & 3


def pack_channels(red, green, blue):
    return (red << 5) | (green << 2) | blue


def expanded_lut_bytes():
    return b"".join(
        struct.pack(">I", (red << 16) | (green << 8) | blue)
        for pixel in range(256)
        for red, green, blue in (rgb332_channels(pixel),)
    )


def filtered_rgb332(source, x, y):
    x0, y0 = x * 2, y * 2
    totals = [0, 0, 0]
    for dy, weight_y in enumerate((1, 2, 1)):
        for dx, weight_x in enumerate((1, 2, 1)):
            sx = min(SOURCE_W - 1, x0 + dx)
            sy = min(SOURCE_H - 1, y0 + dy)
            channels = rgb332_channels(source[sy * SOURCE_W + sx])
            for index, channel in enumerate(channels):
                totals[index] += channel * weight_x * weight_y
    return pack_channels(*((total + 8) >> 4 for total in totals))


def reference_filter(source, background):
    if len(source) != SOURCE_W * SOURCE_H or len(background) != FRAME_W * FRAME_H:
        raise ValueError("source or framebuffer has the wrong size")
    output = bytearray(background)
    for y in range(FILTER_Y, FILTER_END):
        for x in range(FILTER_X, FILTER_X + FILTER_W):
            output[y * FRAME_W + x] = filtered_rgb332(source, x, y)
    return bytes(output)


def native_reference(source):
    return bytes(
        filtered_rgb332(source, x, y)
        for y in range(FRAME_H)
        for x in range(FRAME_W)
    )


def ppm_bytes(rgb332):
    return b"P6\n320 240\n255\n" + b"".join(
        rgb332_to_rgb888(pixel) for pixel in rgb332)
