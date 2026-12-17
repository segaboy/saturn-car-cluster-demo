"""Generate the eight shared-memory SH-2 filter workers."""
import importlib.util
import os
from functools import lru_cache
from pathlib import Path

from src.shared.layout import (
    BACKGROUND_OFFSET,
    CODE_STRIDE,
    COUNTERS_OFFSET,
    DONE_OFFSET,
    FILTER_END,
    FILTER_W,
    FILTER_X,
    FILTER_Y,
    FRAME_H,
    FRAME_OFFSET,
    FRAME_W,
    LUT_OFFSET,
    PLAYER_PORT,
    RAM_BASE,
    SOURCE_OFFSET,
    SOURCE_W,
)


@lru_cache(maxsize=1)
def assembler_class():
    source = os.environ.get("BOOTHUSH_SOURCE")
    if not source:
        executable = os.environ.get("BOOTHUSH_EXE")
        if executable:
            candidate = Path(executable).resolve()
            for parent in candidate.parents:
                if (parent / "ports" / "quake-idea0002" / "guest_asm.py").is_file():
                    source = str(parent)
                    break
    if not source:
        raise RuntimeError(
            "Set BOOTHUSH_SOURCE to the patched BootHush checkout used for this build")
    path = (
        Path(source).resolve(strict=True)
        / "ports" / "quake-idea0002" / "guest_asm.py")
    spec = importlib.util.spec_from_file_location("boothush_guest_asm", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load the guest assembler at {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.AsmSh4


def emit_filter_texel(assembler, x_offset, weight):
    assembler.mov_r(6, 0)
    assembler.add_imm(x_offset, 0)
    assembler.mov_b_ld(0, 0)
    assembler.extu_b(0, 0)
    assembler.shll2(0)
    assembler.add_r(7, 0)
    assembler.mov_l_ld(0, 1)
    if weight == 2:
        assembler.shll(1)
    elif weight == 4:
        assembler.shll2(1)
    assembler.add_r(1, 3)


def build_filter_worker(worker_id):
    code_offset = worker_id * CODE_STRIDE
    entry = RAM_BASE + code_offset
    AsmSh4 = assembler_class()
    assembler = AsmSh4(entry, max_size=CODE_STRIDE, big_endian=True)
    assembler.mov_imm(worker_id, 11)

    assembler.label("copy_row_loop")
    assembler.mov_l_imm32(FRAME_H, 0)
    assembler.cmp_hs(0, 11)
    assembler.bf("copy_row_body")
    assembler.bra("copy_done")
    assembler.nop()
    assembler.label("copy_row_body")

    assembler.mov_r(11, 0)
    assembler.mov_l_imm32(FRAME_W, 1)
    assembler.mul_l(1, 0)
    assembler.sts_macl(0)
    assembler.mov_l_imm32(RAM_BASE + BACKGROUND_OFFSET, 1)
    assembler.add_r(1, 0)
    assembler.mov_r(0, 13)
    assembler.mov_l_imm32(RAM_BASE + FRAME_OFFSET, 1)
    assembler.mov_r(11, 2)
    assembler.mov_l_imm32(FRAME_W, 3)
    assembler.mul_l(3, 2)
    assembler.sts_macl(2)
    assembler.add_r(1, 2)
    assembler.mov_r(2, 14)
    assembler.mov_imm(FRAME_W // 4, 12)

    assembler.label("copy_word_loop")
    assembler.mov_l_ld_inc(13, 0)
    assembler.mov_l_st(0, 14)
    assembler.add_imm(4, 14)
    assembler.dt(12)
    assembler.bf("copy_word_loop")

    assembler.add_imm(8, 11)
    assembler.bra("copy_row_loop")
    assembler.nop()

    assembler.label("copy_done")
    filter_start = FILTER_Y + ((worker_id - FILTER_Y) % 8)
    assembler.mov_imm(filter_start, 11)
    assembler.label("filter_row_loop")
    assembler.mov_l_imm32(FILTER_END, 0)
    assembler.cmp_hs(0, 11)
    assembler.bf("filter_row_body")
    assembler.bra("rows_done")
    assembler.nop()
    assembler.label("filter_row_body")

    assembler.mov_r(11, 0)
    assembler.mov_l_imm32(SOURCE_W * 2, 1)
    assembler.mul_l(1, 0)
    assembler.sts_macl(0)
    assembler.mov_l_imm32(RAM_BASE + SOURCE_OFFSET + FILTER_X * 2, 1)
    assembler.add_r(1, 0)
    assembler.mov_r(0, 13)
    assembler.mov_r(11, 0)
    assembler.mov_l_imm32(FRAME_W, 1)
    assembler.mul_l(1, 0)
    assembler.sts_macl(0)
    assembler.mov_l_imm32(RAM_BASE + FRAME_OFFSET + FILTER_X, 1)
    assembler.add_r(1, 0)
    assembler.mov_r(0, 14)
    assembler.mov_l_imm32(FILTER_W, 12)

    assembler.label("filter_pixel_loop")
    assembler.mov_r(13, 4)
    assembler.bsr("filtered_sample")
    assembler.nop()
    assembler.mov_b_st(0, 14)
    assembler.add_imm(2, 13)
    assembler.add_imm(1, 14)
    assembler.dt(12)
    assembler.bf("filter_pixel_loop")

    assembler.add_imm(8, 11)
    assembler.bra("filter_row_loop")
    assembler.nop()

    assembler.label("rows_done")
    copy_rows = len(range(worker_id, FRAME_H, 8))
    copy_bytes = copy_rows * FRAME_W
    filter_rows = len(range(filter_start, FILTER_END, 8))
    filtered_pixels = filter_rows * FILTER_W
    texel_reads = filtered_pixels * 9
    assembler.mov_l_imm32(RAM_BASE + COUNTERS_OFFSET + worker_id * 12, 1)
    assembler.mov_l_imm32(copy_bytes, 0)
    assembler.mov_l_st_disp(0, 0, 1)
    assembler.mov_l_imm32(filtered_pixels, 0)
    assembler.mov_l_st_disp(0, 1, 1)
    assembler.mov_l_imm32(texel_reads, 0)
    assembler.mov_l_st_disp(0, 2, 1)
    assembler.mov_l_imm32(RAM_BASE + DONE_OFFSET + worker_id, 1)
    assembler.mov_imm(1, 0)
    assembler.mov_b_st(0, 1)

    if worker_id == 0:
        assembler.label("check_all")
        assembler.mov_l_imm32(RAM_BASE + DONE_OFFSET, 1)
        assembler.mov_imm(8, 2)
        assembler.label("check_one")
        assembler.mov_b_ld(1, 0)
        assembler.extu_b(0, 0)
        assembler.cmp_eq_imm(1)
        assembler.bf("check_all")
        assembler.add_imm(1, 1)
        assembler.dt(2)
        assembler.bf("check_one")
        assembler.mov_l_imm32(PLAYER_PORT + 2, 1)
        assembler.mov_imm(1, 0)
        assembler.mov_b_st(0, 1)

    assembler.label("idle")
    assembler.sleep()
    assembler.bra("idle")
    assembler.nop()
    assembler.flush_pool()

    assembler.label("filtered_sample")
    assembler.mov_l_imm32(RAM_BASE + LUT_OFFSET, 7)
    assembler.mov_imm(0, 3)
    assembler.mov_r(4, 6)
    for row_weight in (1, 2, 1):
        for x_offset, column_weight in enumerate((1, 2, 1)):
            emit_filter_texel(
                assembler, x_offset, row_weight * column_weight)
        assembler.mov_l_imm32(SOURCE_W, 0)
        assembler.add_r(0, 6)

    assembler.mov_r(3, 0)
    assembler.and_imm_r0(0xFF)
    assembler.add_imm(8, 0)
    assembler.shlr2(0)
    assembler.shlr2(0)
    assembler.mov_r(0, 7)
    assembler.mov_r(3, 0)
    assembler.shlr8(0)
    assembler.and_imm_r0(0xFF)
    assembler.add_imm(8, 0)
    assembler.shlr2(0)
    assembler.shlr2(0)
    assembler.mov_r(0, 6)
    assembler.mov_r(3, 0)
    assembler.shlr16(0)
    assembler.add_imm(8, 0)
    assembler.shlr2(0)
    assembler.shlr2(0)
    assembler.mov_r(0, 5)
    assembler.mov_r(5, 0)
    assembler.shll2(0)
    assembler.shll2(0)
    assembler.shll(0)
    assembler.mov_r(6, 1)
    assembler.shll2(1)
    assembler.or_r(1, 0)
    assembler.or_r(7, 0)
    assembler.rts()
    assembler.nop()
    assembler.flush_pool()
    return assembler.link()
