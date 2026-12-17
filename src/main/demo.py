#!/usr/bin/env python3
"""Host scene generation, dashboard composition and deterministic capture."""
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

from assets.diagnostic_font import ROWS
from src.shared.layout import (
    BACKGROUND_OFFSET, BOARD, CODE_STRIDE, COUNTERS_OFFSET, CPU_IDS,
    DONE_OFFSET, FILTER_END, FILTER_H, FILTER_W, FILTER_X, FILTER_Y,
    FRAME_H, FRAME_OFFSET, FRAME_W, HEADER_OFFSET,
    LUT_OFFSET, PLAYER_PORT, RAM_BASE, RAM_ID, RAM_SIZE, ROOT, SOURCE_H,
    SOURCE_OFFSET, SOURCE_W, TARGET_FPS, TARGET_FRAME_NS, VIDEO_H, VIDEO_W,
    VIEWPORT_H, VIEWPORT_W, expanded_lut_bytes, filtered_rgb332,
    native_reference, pack_channels, ppm_bytes, reference_filter, rgb332,
    rgb332_channels, rgb332_to_rgb888, sha256_bytes, sha256_file,
)
from src.workers.filter import build_filter_worker


def normalize(vector):
    length = math.sqrt(sum(value * value for value in vector))
    return tuple(value / length for value in vector)


def subtract(left, right):
    return tuple(a - b for a, b in zip(left, right))


def dot(left, right):
    return sum(a * b for a, b in zip(left, right))


def cross(left, right):
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def shade(color, factor):
    return tuple(min(255, max(0, int(channel * factor))) for channel in color)


def blend_color(first, second, amount):
    amount = min(1.0, max(0.0, amount))
    return tuple(
        int(first[index] * (1.0 - amount) + second[index] * amount)
        for index in range(3))


class SceneProjector:
    def __init__(self, yaw, width, height):
        eye = (6.2 * math.sin(yaw), 3.5, 6.2 * math.cos(yaw))
        target = (0.0, 0.55, 0.0)
        self.eye = eye
        self.forward = normalize(subtract(target, eye))
        self.right = normalize(cross(self.forward, (0.0, 1.0, 0.0)))
        self.up = normalize(cross(self.right, self.forward))
        self.cx, self.cy = width * 0.5, height * 0.43
        self.focal = 215.0 * width / FRAME_W

    def camera(self, point):
        relative = subtract(point, self.eye)
        return (
            dot(relative, self.right),
            dot(relative, self.up),
            dot(relative, self.forward),
        )

    def project_camera(self, point):
        scale = self.focal / point[2]
        return (self.cx + point[0] * scale, self.cy - point[1] * scale, point[2])

    def project(self, point):
        camera = self.camera(point)
        if camera[2] <= 0.1:
            return (0.0, 0.0, camera[2])
        return self.project_camera(camera)


def clip_polygon_near(projector, polygon, uv=None, near=0.15):
    camera = [projector.camera(point) for point in polygon]
    attributes = list(uv) if uv else [None] * len(camera)
    output = []
    previous = camera[-1]
    previous_attribute = attributes[-1]
    previous_inside = previous[2] >= near
    for current, current_attribute in zip(camera, attributes):
        current_inside = current[2] >= near
        if current_inside != previous_inside:
            ratio = (near - previous[2]) / (current[2] - previous[2])
            point = tuple(previous[index] + (current[index] - previous[index]) * ratio
                          for index in range(3))
            attribute = None
            if previous_attribute is not None and current_attribute is not None:
                attribute = tuple(
                    previous_attribute[index] +
                    (current_attribute[index] - previous_attribute[index]) * ratio
                    for index in range(2))
            output.append((point, attribute))
        if current_inside:
            output.append((current, current_attribute))
        previous = current
        previous_attribute = current_attribute
        previous_inside = current_inside
    return output


FLOOR_TEXTURE_SIZE = 64


def floor_texture():
    texture = bytearray()
    for y in range(FLOOR_TEXTURE_SIZE):
        for x in range(FLOOR_TEXTURE_SIZE):
            grain = ((x * 17 + y * 31 + x * y * 3) % 23) - 11
            broad = ((x // 8 * 19 + y // 8 * 29 +
                      (x // 8) * (y // 8) * 7) % 17) - 8
            pore = ((x // 2 * 11 + y // 3 * 13) % 29) - 14
            crack = ((x * 7 + y * 11 + x * y * 3) % 67) < 4
            lichen = ((x * 13 + y * 5 + x * y * 2) % 89) < 4
            base = 86 + grain + broad * 2 + pore // 2
            if crack:
                color = (max(39, base - 25), max(40, base - 23),
                         max(37, base - 21))
            elif lichen:
                color = (base - 4, base + 9, base - 13)
            else:
                color = (base + 2, base, base - 10)
            texture.extend(color)
    return bytes(texture)


def snow_rock_texture():
    texture = bytearray(FLOOR_TEXTURE)
    for y in range(FLOOR_TEXTURE_SIZE):
        for x in range(FLOOR_TEXTURE_SIZE):
            offset = (y * FLOOR_TEXTURE_SIZE + x) * 3
            snow = ((x * 11 + y * 23 + x * y * 5 + 17) % 53) < 8
            if snow:
                sparkle = ((x * 7 + y * 3) % 17)
                color = (194 + sparkle, 207 + sparkle, 210 + sparkle)
                texture[offset:offset + 3] = bytes(
                    min(255, channel) for channel in color)
    return bytes(texture)


def trail_texture():
    texture = bytearray()
    for y in range(FLOOR_TEXTURE_SIZE):
        for x in range(FLOOR_TEXTURE_SIZE):
            grain = ((x * 23 + y * 41 + x * y * 7) % 25) - 12
            base = 103 + grain
            if x in (14, 15, 16, 46, 47, 48):
                color = (base - 18, base - 24, base - 25)
            elif ((x * 5 + y * 19) % 31) < 3:
                color = (base + 12, base + 8, base - 3)
            else:
                color = (base, base - 12, base - 24)
            texture.extend(max(0, min(255, channel)) for channel in color)
    return bytes(texture)


FLOOR_TEXTURE = floor_texture()
SNOW_ROCK_TEXTURE = snow_rock_texture()
TRAIL_TEXTURE = trail_texture()


def car_texture(kind):
    texture = bytearray()
    for y in range(32):
        for x in range(32):
            noise = ((x * 29 + y * 17 + x * y * 7) % 13) - 6
            if kind == "paint":
                stripe = 4 <= y < 6 or 25 <= y < 27
                color = (
                    228 + (noise if stripe else noise // 2),
                    34 + (80 if stripe else 10),
                    24 + (34 if stripe else noise // 3),
                )
            elif kind == "glass":
                reflection = max(0, 70 - abs(x - y * 2 - 3) * 8)
                color = (
                    22 + reflection // 5,
                    52 + reflection // 3,
                    73 + reflection,
                )
            else:
                radial = abs(x - 16) + abs(y - 16)
                base = 126 + 3 * ((x + y) & 1) + max(0, 22 - radial)
                color = (base, base + 7, min(255, base + 15))
            texture.extend(max(0, min(255, channel)) for channel in color)
    return bytes(texture)


PAINT_TEXTURE = car_texture("paint")
GLASS_TEXTURE = car_texture("glass")
METAL_TEXTURE = car_texture("metal")
FLOOR_SURFACE_TEXTURE = (FLOOR_TEXTURE, FLOOR_TEXTURE_SIZE)
SNOW_ROCK_SURFACE_TEXTURE = (SNOW_ROCK_TEXTURE, FLOOR_TEXTURE_SIZE)
TRAIL_SURFACE_TEXTURE = (TRAIL_TEXTURE, FLOOR_TEXTURE_SIZE)
PAINT_SURFACE_TEXTURE = (PAINT_TEXTURE, 32)
GLASS_SURFACE_TEXTURE = (GLASS_TEXTURE, 32)
METAL_SURFACE_TEXTURE = (METAL_TEXTURE, 32)
QUAD_UV = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
LIGHT_POSITION = (-4.5, 8.0, 6.0)


def sample_texture(texture, u, v):
    data, size = texture
    u %= 1.0
    v %= 1.0
    x = min(size - 1, int(u * size))
    y = min(size - 1, int(v * size))
    offset = (y * size + x) * 3
    return data[offset], data[offset + 1], data[offset + 2]


def light_texture(color, diffuse=1.0, specular=0.0):
    return tuple(
        min(255, max(0, int(channel * diffuse + specular * 255)))
        for channel in color)


def rasterize_triangle(rgb, z_buffer, triangle, uv, color, width, height,
                       texture=None, lighting=1.0, specular=0.0, alpha=1.0):
    x0, y0, z0 = triangle[0]
    x1, y1, z1 = triangle[1]
    x2, y2, z2 = triangle[2]
    denominator = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(denominator) < 0.000001:
        return
    left = max(0, int(min(x0, x1, x2)))
    right = min(width - 1, int(max(x0, x1, x2)) + 1)
    top = max(0, int(min(y0, y1, y2)))
    bottom = min(height - 1, int(max(y0, y1, y2)) + 1)
    q0, q1, q2 = 1.0 / z0, 1.0 / z1, 1.0 / z2
    for y in range(top, bottom + 1):
        sample_y = y + 0.5
        row = y * width
        for x in range(left, right + 1):
            sample_x = x + 0.5
            w0 = ((y1 - y2) * (sample_x - x2) + (x2 - x1) * (sample_y - y2)) / denominator
            w1 = ((y2 - y0) * (sample_x - x2) + (x0 - x2) * (sample_y - y2)) / denominator
            w2 = 1.0 - w0 - w1
            if w0 < -0.00001 or w1 < -0.00001 or w2 < -0.00001:
                continue
            reciprocal_depth = w0 * q0 + w1 * q1 + w2 * q2
            depth = 1.0 / reciprocal_depth
            index = row + x
            if depth >= z_buffer[index] - 0.0001:
                continue
            z_buffer[index] = depth
            pixel = color
            if texture is not None:
                u = (w0 * uv[0][0] * q0 + w1 * uv[1][0] * q1 + w2 * uv[2][0] * q2)
                v = (w0 * uv[0][1] * q0 + w1 * uv[1][1] * q1 + w2 * uv[2][1] * q2)
                u /= reciprocal_depth
                v /= reciprocal_depth
                pixel = sample_texture(texture, u, v)
            if texture is not None or lighting != 1.0 or specular:
                pixel = light_texture(pixel, lighting, specular)
            offset = index * 3
            if alpha < 1.0:
                rgb[offset] = int(rgb[offset] * (1.0 - alpha) + pixel[0] * alpha)
                rgb[offset + 1] = int(rgb[offset + 1] * (1.0 - alpha) + pixel[1] * alpha)
                rgb[offset + 2] = int(rgb[offset + 2] * (1.0 - alpha) + pixel[2] * alpha)
            else:
                rgb[offset:offset + 3] = bytes(pixel)


def rasterize_polygon(rgb, z_buffer, projector, polygon, color, width, height,
                      uv=None, texture=None, lighting=1.0, specular=0.0,
                      alpha=1.0):
    clipped = clip_polygon_near(projector, polygon, uv)
    if len(clipped) < 3:
        return
    projected = [projector.project_camera(point) for point, _ in clipped]
    attributes = [attribute for _, attribute in clipped]
    for index in range(1, len(projected) - 1):
        triangle = (projected[0], projected[index], projected[index + 1])
        triangle_uv = (attributes[0], attributes[index], attributes[index + 1])
        rasterize_triangle(
            rgb, z_buffer, triangle, triangle_uv, color, width, height,
            texture=texture, lighting=lighting, specular=specular, alpha=alpha)


def box_faces(minimum, maximum, color, texture=None):
    x0, y0, z0 = minimum
    x1, y1, z1 = maximum
    vertices = (
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
    )
    quads = (
        (0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
        (3, 2, 6, 7), (1, 5, 6, 2), (0, 3, 7, 4),
    )
    if texture is None:
        return [(tuple(vertices[index] for index in quad), color) for quad in quads]
    return [(tuple(vertices[index] for index in quad), color, QUAD_UV, texture)
            for quad in quads]


BODY_SECTIONS = (
    (-2.15, 0.94, 0.28, 0.72),
    (-1.62, 1.10, 0.21, 0.89),
    (-0.72, 1.24, 0.18, 0.98),
    (0.62, 1.23, 0.20, 0.95),
    (1.40, 1.12, 0.26, 0.86),
    (2.08, 0.91, 0.35, 0.70),
)


def body_dimensions(z):
    if z <= BODY_SECTIONS[0][0]:
        _, width, bottom, top = BODY_SECTIONS[0]
        return width, bottom, top
    if z >= BODY_SECTIONS[-1][0]:
        _, width, bottom, top = BODY_SECTIONS[-1]
        return width, bottom, top
    for first, second in zip(BODY_SECTIONS, BODY_SECTIONS[1:]):
        if first[0] <= z <= second[0]:
            amount = (z - first[0]) / (second[0] - first[0])
            return tuple(first[index] + (second[index] - first[index]) * amount
                         for index in range(1, 4))
    return BODY_SECTIONS[-1][1:]


def body_ring(section):
    z, width, bottom, top = section
    return (
        (-width * 0.92, bottom, z),
        (width * 0.92, bottom, z),
        (width, bottom + (top - bottom) * 0.35, z),
        (width * 0.93, top, z),
        (-width * 0.93, top, z),
        (-width, bottom + (top - bottom) * 0.35, z),
    )


def body_shell_faces():
    rings = [body_ring(section) for section in BODY_SECTIONS]
    faces = []
    for current, following in zip(rings, rings[1:]):
        for edge in range(6):
            next_edge = (edge + 1) % 6
            faces.append((
                (current[edge], current[next_edge],
                 following[next_edge], following[edge]),
                (214, 38, 24), QUAD_UV, PAINT_SURFACE_TEXTURE))
    for ring in (rings[0], rings[-1]):
        center = tuple(sum(point[index] for point in ring) / len(ring)
                       for index in range(3))
        for edge in range(6):
            faces.append((
                (center, ring[edge], ring[(edge + 1) % 6]),
                (190, 29, 20), QUAD_UV[:3], PAINT_SURFACE_TEXTURE))
    return faces


def wheel_arch_faces(x, z, radius=0.65):
    faces = []
    inner_radius = radius - 0.08
    count = 10
    outside = x - 0.012 if x < 0 else x + 0.012
    for index in range(count):
        angle0 = math.pi * index / count
        angle1 = math.pi * (index + 1) / count
        outer0 = (outside, 0.52 + math.sin(angle0) * radius,
                  z + math.cos(angle0) * radius)
        outer1 = (outside, 0.52 + math.sin(angle1) * radius,
                  z + math.cos(angle1) * radius)
        inner1 = (outside, 0.52 + math.sin(angle1) * inner_radius,
                  z + math.cos(angle1) * inner_radius)
        inner0 = (outside, 0.52 + math.sin(angle0) * inner_radius,
                  z + math.cos(angle0) * inner_radius)
        faces.append(((outer0, outer1, inner1, inner0),
                      (211, 38, 23), QUAD_UV, PAINT_SURFACE_TEXTURE))
    return faces


def wheel_faces(x, z, radius=0.52):
    polygons = []
    count = 16
    ring = []
    inner_ring = []
    rim = []
    hub = []
    outside = x - 0.01 if x < 0 else x + 0.01
    inner = x + 0.16 if x < 0 else x - 0.16
    for index in range(count):
        angle = 2 * math.pi * index / count
        ring.append((x, 0.52 + math.sin(angle) * radius, z + math.cos(angle) * radius))
        inner_ring.append((inner, 0.52 + math.sin(angle) * radius,
                           z + math.cos(angle) * radius))
        rim.append((outside, 0.52 + math.sin(angle) * radius * 0.58,
                    z + math.cos(angle) * radius * 0.58))
        hub.append((outside, 0.52 + math.sin(angle) * radius * 0.18,
                    z + math.cos(angle) * radius * 0.18))
    center = (outside, 0.52, z)
    for index in range(count):
        following = (index + 1) % count
        polygons.append((
            (ring[index], inner_ring[index], inner_ring[following], ring[following]),
            (20, 23, 27), QUAD_UV, METAL_SURFACE_TEXTURE))
        polygons.append(((center, ring[index], ring[following]), (18, 20, 24)))
        polygons.append((
            (center, rim[index], rim[following]), (154, 162, 171),
            ((0.5, 0.5), (0.0, 0.0), (1.0, 0.0)), METAL_SURFACE_TEXTURE))
        if index % 2 == 0:
            polygons.append(((hub[index], rim[index], rim[following],
                              hub[following]), (222, 228, 232),
                             QUAD_UV, METAL_SURFACE_TEXTURE))
        polygons.append(((center, hub[index], hub[following]), (64, 70, 78)))
    return polygons


def cabin_faces():
    glass = (28, 45, 62)
    body = (194, 35, 23)
    roof = (224, 44, 27)
    left_bottom_front = (-1.03, 0.86, 0.90)
    right_bottom_front = (1.03, 0.86, 0.90)
    left_bottom_rear = (-1.03, 0.86, -1.02)
    right_bottom_rear = (1.03, 0.86, -1.02)
    left_top_front = (-0.78, 1.48, 0.42)
    right_top_front = (0.78, 1.48, 0.42)
    left_top_rear = (-0.78, 1.49, -0.72)
    right_top_rear = (0.78, 1.49, -0.72)
    return [
        ((left_bottom_front, right_bottom_front, right_top_front, left_top_front),
         glass, QUAD_UV, GLASS_SURFACE_TEXTURE),
        ((right_bottom_rear, left_bottom_rear, left_top_rear, right_top_rear),
         glass, QUAD_UV, GLASS_SURFACE_TEXTURE),
        (((-1.045, 0.89, -0.91), (-0.805, 1.46, -0.64),
          (-0.805, 1.46, -0.08), (-1.045, 0.89, -0.08)),
         glass, QUAD_UV, GLASS_SURFACE_TEXTURE),
        (((-1.045, 0.89, 0.04), (-0.805, 1.46, 0.04),
          (-0.805, 1.45, 0.38), (-1.045, 0.89, 0.77)),
         glass, QUAD_UV, GLASS_SURFACE_TEXTURE),
        (((1.045, 0.89, -0.91), (1.045, 0.89, -0.08),
          (0.805, 1.46, -0.08), (0.805, 1.46, -0.64)),
         glass, QUAD_UV, GLASS_SURFACE_TEXTURE),
        (((1.045, 0.89, 0.04), (1.045, 0.89, 0.77),
          (0.805, 1.45, 0.38), (0.805, 1.46, 0.04)),
         glass, QUAD_UV, GLASS_SURFACE_TEXTURE),
        ((left_top_front, right_top_front, right_top_rear, left_top_rear), roof),
        ((left_bottom_front, left_top_front, left_top_rear, left_bottom_rear), body),
        ((right_bottom_rear, right_top_rear, right_top_front, right_bottom_front), body),
    ]


def sports_panel_faces():
    paint = PAINT_SURFACE_TEXTURE
    faces = []

    for column in range(3):
        for row in range(2):
            x0 = -1.08 + column * 0.72
            x1 = x0 + 0.68
            z0 = 0.74 + row * 0.58
            z1 = z0 + 0.54
            y0 = body_dimensions(z0)[2] + 0.012
            y1 = body_dimensions(z1)[2] + 0.012
            faces.append((
                ((x0, y0, z0), (x1, y0, z0),
                 (x1, y1, z1), (x0, y1, z1)),
                (228, 47, 27), QUAD_UV, paint))

    for column in range(2):
        for row in range(2):
            x0 = -0.78 + column * 0.78
            x1 = x0 + 0.76
            z0 = -0.67 + row * 0.60
            z1 = z0 + 0.56
            faces.append((
                ((x0, 1.502, z0), (x1, 1.502, z0),
                 (x1, 1.502, z1), (x0, 1.502, z1)),
                (224, 44, 27), QUAD_UV, paint))

    for side in (-1, 1):
        for row in range(2):
            y0 = 0.49 + row * 0.21
            y1 = y0 + 0.19
            for column in range(3):
                z0 = -0.84 + column * 0.58
                z1 = z0 + 0.54
                x0 = side * (body_dimensions(z0)[0] + 0.012)
                x1 = side * (body_dimensions(z1)[0] + 0.012)
                order = (
                    (x0, y0, z0), (x1, y0, z1),
                    (x1, y1, z1), (x0, y1, z0))
                faces.append((order, (212, 38, 24), QUAD_UV, paint))

    for index in range(7):
        x0 = -0.42 + index * 0.12
        faces.append((
            ((x0, 0.405, 2.087), (x0 + 0.055, 0.405, 2.087),
             (x0 + 0.055, 0.605, 2.087), (x0, 0.605, 2.087)),
            (17, 22, 28)))
        faces.append((
            ((x0, 0.38, -2.087), (x0 + 0.055, 0.38, -2.087),
             (x0 + 0.055, 0.54, -2.087), (x0, 0.54, -2.087)),
            (17, 22, 28)))

    for side in (-1, 1):
        x0, x1 = (side * 0.55, side * 0.92)
        for z0 in (0.94, 1.30):
            y0 = body_dimensions(z0)[2] + 0.014
            y1 = body_dimensions(z0 + 0.20)[2] + 0.014
            faces.append((
                ((x0, y0, z0), (x1, y0, z0),
                 (x1, y1, z0 + 0.20), (x0, y1, z0 + 0.20)),
                (18, 24, 31)))
        faces.append((
            ((side * 1.262, 0.58, -0.24), (side * 1.262, 0.58, 0.28),
             (side * 1.262, 0.82, 0.20), (side * 1.262, 0.82, -0.16)),
            (17, 22, 28)))

    faces += box_faces((-1.46, 1.03, 0.25), (-1.18, 1.20, 0.56),
                       (224, 43, 27), paint)
    faces += box_faces((1.18, 1.03, 0.25), (1.46, 1.20, 0.56),
                       (224, 43, 27), paint)
    faces += box_faces((-1.28, 0.20, 1.72), (1.28, 0.31, 2.14),
                       (24, 27, 33))
    faces += box_faces((-1.28, 0.20, -2.14), (1.28, 0.31, -1.72),
                       (24, 27, 33))
    return faces


def scene_polygons():
    paint = PAINT_SURFACE_TEXTURE
    polygons = body_shell_faces()
    polygons += cabin_faces()
    polygons += [
        (((-0.16, body_dimensions(0.76)[2] + 0.015, 0.76),
          (0.16, body_dimensions(0.76)[2] + 0.015, 0.76),
          (0.12, body_dimensions(1.93)[2] + 0.015, 1.93),
          (-0.12, body_dimensions(1.93)[2] + 0.015, 1.93)),
         (240, 226, 190)),
        (((-0.86, 0.47, 2.071), (-0.40, 0.47, 2.071),
          (-0.34, 0.70, 2.071), (-0.80, 0.70, 2.071)), (232, 228, 188)),
        (((0.40, 0.47, 2.071), (0.86, 0.47, 2.071),
          (0.80, 0.70, 2.071), (0.34, 0.70, 2.071)), (232, 228, 188)),
        (((-0.48, 0.38, 2.081), (0.48, 0.38, 2.081),
          (0.48, 0.62, 2.081), (-0.48, 0.62, 2.081)), (20, 24, 31)),
        (((-1.06, 0.46, -2.071), (-0.60, 0.46, -2.071),
          (-0.60, 0.66, -2.071), (-1.06, 0.66, -2.071)), (230, 42, 28)),
        (((0.60, 0.46, -2.071), (1.06, 0.46, -2.071),
          (1.06, 0.66, -2.071), (0.60, 0.66, -2.071)), (230, 42, 28)),
        (((-1.18, 1.15, -1.94), (1.18, 1.15, -1.94),
          (1.18, 1.15, -2.18), (-1.18, 1.15, -2.18)), (44, 46, 52)),
        (((-1.31, 0.69, -1.82), (-1.20, 0.69, -1.82),
          (-1.20, 0.44, 1.80), (-1.31, 0.44, 1.80)), (246, 224, 210)),
        (((1.20, 0.44, 1.80), (1.20, 0.69, -1.82),
          (1.31, 0.69, -1.82), (1.31, 0.44, 1.80)), (246, 224, 210)),
        (((-1.31, 1.13, -0.18), (-1.31, 0.99, 0.30),
          (-1.18, 1.00, 0.30), (-1.18, 1.13, -0.18)), (20, 23, 30)),
        (((1.18, 1.13, -0.18), (1.18, 1.00, 0.30),
          (1.31, 0.99, 0.30), (1.31, 1.13, -0.18)), (20, 23, 30)),
    ]
    polygons += sports_panel_faces()
    for side in (-1.265, 1.265):
        for z in (-1.36, 1.38):
            polygons.extend(wheel_faces(side, z))
            polygons.extend(wheel_arch_faces(side, z))
    return polygons


CAR_SURFACES = scene_polygons()
CAR_QUAD_COUNT = sum(len(surface[0]) == 4 for surface in CAR_SURFACES)
CAR_POLYGON_COUNT = len(CAR_SURFACES)


def fill_polygon(rgb, points, color, width, height):
    if not points:
        return
    minimum_y = max(0, int(min(point[1] for point in points)))
    maximum_y = min(height - 1, int(max(point[1] for point in points) + 1))
    for y in range(minimum_y, maximum_y + 1):
        scan_y = y + 0.5
        intersections = []
        for index, first in enumerate(points):
            second = points[(index + 1) % len(points)]
            if (first[1] <= scan_y < second[1]) or (second[1] <= scan_y < first[1]):
                intersections.append(first[0] + (scan_y - first[1]) *
                                     (second[0] - first[0]) / (second[1] - first[1]))
        intersections.sort()
        for left, right in zip(intersections[0::2], intersections[1::2]):
            start = max(0, int(left))
            end = min(width - 1, int(right + 0.5))
            for x in range(start, end + 1):
                offset = (y * width + x) * 3
                rgb[offset:offset + 3] = bytes(color)


def blend_soft_disc(rgb, width, height, center_x, center_y, radius_x,
                    radius_y, color, opacity, exponent=2.0):
    left = max(0, int(center_x - radius_x))
    right = min(width - 1, int(center_x + radius_x))
    top = max(0, int(center_y - radius_y))
    bottom = min(height - 1, int(center_y + radius_y))
    for y in range(top, bottom + 1):
        dy = (y + 0.5 - center_y) / radius_y
        for x in range(left, right + 1):
            dx = (x + 0.5 - center_x) / radius_x
            distance = dx * dx + dy * dy
            if distance >= 1.0:
                continue
            alpha = opacity * (1.0 - distance) ** exponent
            offset = (y * width + x) * 3
            rgb[offset] = int(rgb[offset] * (1.0 - alpha) + color[0] * alpha)
            rgb[offset + 1] = int(
                rgb[offset + 1] * (1.0 - alpha) + color[1] * alpha)
            rgb[offset + 2] = int(
                rgb[offset + 2] * (1.0 - alpha) + color[2] * alpha)


@lru_cache(maxsize=4)
def sky_background(width, height):
    sky = bytearray(width * height * 3)
    zenith = (20, 49, 91)
    horizon = (170, 191, 186)
    for y in range(height):
        vertical = y / max(1, height - 1)
        color = blend_color(zenith, horizon, vertical ** 0.68)
        row = bytes(color) * width
        sky[y * width * 3:(y + 1) * width * 3] = row

    blend_soft_disc(
        sky, width, height, width * 0.77, height * 0.18,
        width * 0.23, height * 0.22, (255, 218, 151), 0.23, 2.5)
    blend_soft_disc(
        sky, width, height, width * 0.77, height * 0.18,
        width * 0.035, height * 0.047, (255, 244, 199), 0.78, 1.8)

    clouds = (
        (0.08, 0.19, 0.18, 0.035, 0.18),
        (0.18, 0.205, 0.14, 0.042, 0.14),
        (0.29, 0.225, 0.12, 0.032, 0.13),
        (0.47, 0.13, 0.13, 0.026, 0.12),
        (0.57, 0.145, 0.19, 0.034, 0.15),
        (0.89, 0.33, 0.17, 0.035, 0.12),
        (0.72, 0.36, 0.20, 0.042, 0.13),
    )
    for x, y, radius_x, radius_y, opacity in clouds:
        blend_soft_disc(
            sky, width, height, width * x, height * y,
            width * radius_x, height * radius_y,
            (218, 227, 228), opacity, 2.2)
    return bytes(sky)


MOUNTAIN_SEGMENTS = 48


def integer_noise(first, second):
    value = (
        (first + 1) * 73856093 + (second + 1) * 19349663
    ) & 0xFFFFFFFF
    value ^= value >> 16
    value = (value * 0x27D4EB2D) & 0xFFFFFFFF
    value ^= value >> 15
    return (value & 0xFFFFFF) / 0xFFFFFF - 0.5


def mountain_noise(ring, segment):
    return integer_noise(ring, segment)


def mountain_vertex(radius, height, segment, ring):
    angle = 2 * math.pi * segment / MOUNTAIN_SEGMENTS
    variation = 0.0 if ring <= 1 else mountain_noise(ring, segment)
    ridge = 0.0 if ring <= 1 else integer_noise(
        ring * 17, segment // 3)
    radial = radius * (1.0 + variation * 0.13 + ridge * 0.035)
    elevation = height + variation * (
        0.15 if ring <= 1 else min(2.4, -height * 0.11))
    return (radial * math.cos(angle), elevation, radial * math.sin(angle))


DISTANT_MOUNTAIN_LAYERS = (
    (84.0, -21.0, 23.0, 0.34, (48, 68, 84)),
    (116.0, -29.0, 36.0, 0.49, (63, 81, 96)),
    (154.0, -37.0, 45.0, 0.64, (76, 93, 105)),
)
DISTANT_SEGMENTS = 64
ATMOSPHERIC_HAZE = (172, 193, 191)


def distant_peak(radius_index, layer, peak, base):
    broad = integer_noise(layer * 23 + 5, radius_index // 4)
    detail = integer_noise(layer * 31 + 11, radius_index)
    profile = min(1.0, max(0.15, 0.51 + broad * 0.50 + detail * 0.24))
    return base + peak * profile


def draw_distant_mountains(rgb, z_buffer, projector, width, height):
    for layer in reversed(range(len(DISTANT_MOUNTAIN_LAYERS))):
        radius, base, peak, fog, color = DISTANT_MOUNTAIN_LAYERS[layer]
        ridge_color = blend_color(color, ATMOSPHERIC_HAZE, fog)
        snow_color = blend_color((202, 215, 217), ATMOSPHERIC_HAZE, fog * 0.7)
        for segment in range(DISTANT_SEGMENTS):
            angle0 = 2 * math.pi * segment / DISTANT_SEGMENTS
            angle1 = 2 * math.pi * (segment + 1) / DISTANT_SEGMENTS
            peak0_y = distant_peak(segment, layer, peak, base)
            peak1_y = distant_peak(segment + 1, layer, peak, base)
            peak0 = (
                radius * math.cos(angle0), peak0_y,
                radius * math.sin(angle0))
            peak1 = (
                radius * math.cos(angle1), peak1_y,
                radius * math.sin(angle1))
            foot0 = (
                (radius + 18.0) * math.cos(angle0), base,
                (radius + 18.0) * math.sin(angle0))
            foot1 = (
                (radius + 18.0) * math.cos(angle1), base,
                (radius + 18.0) * math.sin(angle1))
            shoulder = 0.28 + 0.06 * max(0.0, integer_noise(
                layer * 43, segment))
            shoulder0 = tuple(
                peak0[index] + (foot0[index] - peak0[index]) * shoulder
                for index in range(3))
            shoulder1 = tuple(
                peak1[index] + (foot1[index] - peak1[index]) * shoulder
                for index in range(3))
            facet = 0.88 + 0.13 * max(
                0.0, integer_noise(layer * 17 + 9, segment))
            lower_color = shade(ridge_color, facet)
            rasterize_polygon(
                rgb, z_buffer, projector,
                (shoulder0, shoulder1, foot1, foot0),
                lower_color, width, height)
            snowline = base + peak * (0.58 - 0.08 * layer)
            upper_color = snow_color if (
                peak0_y > snowline and peak1_y > snowline
            ) else shade(ridge_color, 1.10)
            rasterize_polygon(
                rgb, z_buffer, projector,
                (peak0, peak1, shoulder1, shoulder0),
                upper_color, width, height)


TERRAIN_LEVELS = (0.0, -0.45, -1.9, -4.4, -8.1, -14.0, -23.0, -36.0, -55.0)
TERRAIN_RADII = (4.4, 6.0, 9.0, 13.5, 21.0, 34.0, 55.0, 89.0, 138.0)


def terrain_has_snow(ring, segment):
    return (
        0 < ring <= 4 and
        (ring * 97 + segment * 37 + segment * segment * 3) % 101 < 23
    )


def draw_ground(rgb, z_buffer, projector, width, height):
    draw_distant_mountains(rgb, z_buffer, projector, width, height)
    rings = [
        [mountain_vertex(radius, level, segment, ring)
         for segment in range(MOUNTAIN_SEGMENTS)]
        for ring, (radius, level) in enumerate(
            zip(TERRAIN_RADII, TERRAIN_LEVELS))
    ]
    for segment in range(MOUNTAIN_SEGMENTS):
        following = (segment + 1) % MOUNTAIN_SEGMENTS
        summit = ((0.0, 0.0, 0.0), rings[0][segment], rings[0][following])
        uv = ((0.5, 0.5), (rings[0][segment][0] * 0.16 + 0.5,
                            rings[0][segment][2] * 0.16 + 0.5),
              (rings[0][following][0] * 0.16 + 0.5,
               rings[0][following][2] * 0.16 + 0.5))
        rasterize_polygon(
            rgb, z_buffer, projector, summit, (0, 0, 0), width, height,
            uv=uv, texture=FLOOR_SURFACE_TEXTURE, lighting=0.96)
        for ring_index in range(len(rings) - 1):
            inner0, inner1 = rings[ring_index][segment], rings[ring_index][following]
            outer0, outer1 = rings[ring_index + 1][segment], rings[ring_index + 1][following]
            polygon = (inner0, inner1, outer1, outer0)
            polygon_uv = tuple(
                (point[0] * 0.12 + 0.5, point[2] * 0.12 + 0.5)
                for point in polygon)
            normal = cross(subtract(inner1, inner0), subtract(outer0, inner0))
            length = math.sqrt(sum(value * value for value in normal))
            normal = tuple(value / length for value in normal) if length else (0, 1, 0)
            lighting = 0.58 + 0.28 * max(0.0, dot(
                normal, normalize((0.35, 0.85, 0.25))))
            texture = (
                SNOW_ROCK_SURFACE_TEXTURE
                if terrain_has_snow(ring_index, segment)
                else FLOOR_SURFACE_TEXTURE
            )
            rasterize_polygon(
                rgb, z_buffer, projector, polygon, (0, 0, 0), width, height,
                uv=polygon_uv, texture=texture, lighting=lighting)


SUMMIT_TRAIL = (
    (-4.02, -1.92),
    (-3.42, -1.36),
    (-2.92, -0.55),
    (-2.88, 0.62),
    (-3.34, 1.58),
    (-3.95, 2.17),
)


def draw_summit_trail(rgb, z_buffer, projector, width, height):
    half_width = 0.29
    for index in range(len(SUMMIT_TRAIL) - 1):
        start_x, start_z = SUMMIT_TRAIL[index]
        end_x, end_z = SUMMIT_TRAIL[index + 1]
        delta_x, delta_z = end_x - start_x, end_z - start_z
        length = math.hypot(delta_x, delta_z)
        perpendicular_x = -delta_z / length * half_width
        perpendicular_z = delta_x / length * half_width
        polygon = (
            (start_x + perpendicular_x, 0.018, start_z + perpendicular_z),
            (end_x + perpendicular_x, 0.018, end_z + perpendicular_z),
            (end_x - perpendicular_x, 0.018, end_z - perpendicular_z),
            (start_x - perpendicular_x, 0.018, start_z - perpendicular_z),
        )
        rasterize_polygon(
            rgb, z_buffer, projector, polygon, (0, 0, 0), width, height,
            uv=QUAD_UV, texture=TRAIL_SURFACE_TEXTURE, lighting=0.82)


BOULDER_SPECS = (
    (-3.20, 0.18, 0.50, 0.015),
    (-2.58, 2.64, 0.30, 0.015),
    (2.90, 1.72, 0.44, 0.015),
    (3.22, -2.03, 0.56, 0.015),
    (2.56, -0.62, 0.27, 0.015),
    (-5.45, 1.35, 0.52, -0.38),
    (5.55, -1.25, 0.64, -0.46),
)


def draw_boulder(rgb, z_buffer, projector, center_x, center_z, size,
                 base_y, width, height):
    ring = []
    for index in range(6):
        angle = 2 * math.pi * index / 6
        roughness = 0.82 + 0.18 * integer_noise(index, int(size * 100))
        ring.append((
            center_x + math.cos(angle) * size * roughness,
            base_y,
            center_z + math.sin(angle) * size * roughness,
        ))
    peak = (
        center_x + size * 0.18,
        base_y + size * 0.92,
        center_z - size * 0.11,
    )
    for index in range(6):
        polygon = (ring[index], ring[(index + 1) % 6], peak)
        normal = normalize(cross(
            subtract(polygon[1], polygon[0]),
            subtract(polygon[2], polygon[0])))
        center = tuple(sum(point[axis] for point in polygon) / 3
                       for axis in range(3))
        if dot(normal, subtract(projector.eye, center)) < 0.0:
            normal = tuple(-value for value in normal)
        sunlight = max(0.0, dot(normal, normalize((0.30, 0.88, 0.36))))
        variation = 0.94 + 0.08 * integer_noise(
            index * 13, int(center_x * 17 + center_z * 23))
        color = shade((91, 89, 78), (0.52 + 0.34 * sunlight) * variation)
        rasterize_polygon(
            rgb, z_buffer, projector, polygon, color, width, height)


SHRUB_SPECS = (
    (-3.05, -1.72, 0.38, 0.02),
    (-2.88, 3.18, 0.31, 0.02),
    (3.46, 0.42, 0.41, 0.02),
    (2.28, -3.24, 0.30, 0.02),
    (-5.12, 2.83, 0.38, -0.68),
    (5.00, 3.02, 0.42, -0.74),
)


def draw_alpine_scrub(rgb, z_buffer, projector, center_x, center_z, size,
                      base_y, width, height):
    colors = ((47, 76, 48), (60, 88, 55), (77, 96, 57), (92, 103, 63))
    for index in range(7):
        angle = 2 * math.pi * index / 7 + 0.37
        radius = size * (0.76 + 0.16 * integer_noise(index, 7))
        tangent_x, tangent_z = -math.sin(angle), math.cos(angle)
        tip = (
            center_x + math.cos(angle) * radius * 0.48,
            base_y + size * (0.72 + 0.13 * integer_noise(index, 5)),
            center_z + math.sin(angle) * radius * 0.48,
        )
        polygon = (
            (center_x + tangent_x * radius * 0.18, base_y,
             center_z + tangent_z * radius * 0.18),
            (center_x - tangent_x * radius * 0.18, base_y,
             center_z - tangent_z * radius * 0.18),
            tip,
        )
        rasterize_polygon(
            rgb, z_buffer, projector, polygon,
            colors[index % len(colors)], width, height)


PINE_SPECS = (
    (-7.10, -3.20, 1.82, -1.16),
    (6.52, 5.18, 1.46, -1.24),
)


def draw_pine(rgb, z_buffer, projector, center_x, center_z, tree_height,
              base_y, width, height):
    trunk = box_faces(
        (center_x - 0.055, base_y, center_z - 0.055),
        (center_x + 0.055, base_y + tree_height * 0.72,
         center_z + 0.055),
        (82, 58, 39))
    for polygon, color in trunk:
        rasterize_polygon(
            rgb, z_buffer, projector, polygon, color, width, height)

    levels = (
        (0.21, 0.64, 0.31, (35, 70, 52)),
        (0.43, 0.83, 0.24, (39, 80, 57)),
        (0.62, 1.00, 0.16, (45, 89, 62)),
    )
    for base_fraction, tip_fraction, radius_fraction, color in levels:
        radius = tree_height * radius_fraction
        ring = [
            (
                center_x + math.cos(2 * math.pi * index / 6) * radius,
                base_y + tree_height * base_fraction,
                center_z + math.sin(2 * math.pi * index / 6) * radius,
            )
            for index in range(6)
        ]
        tip = (
            center_x, base_y + tree_height * tip_fraction, center_z)
        for index in range(6):
            polygon = (ring[index], ring[(index + 1) % 6], tip)
            normal = normalize(cross(
                subtract(polygon[1], polygon[0]),
                subtract(polygon[2], polygon[0])))
            lighting = 0.62 + 0.38 * max(
                0.0, dot(normal, normalize((0.35, 0.82, 0.31))))
            rasterize_polygon(
                rgb, z_buffer, projector, polygon, shade(color, lighting),
                width, height)


def draw_environment_details(rgb, z_buffer, projector, width, height):
    draw_summit_trail(rgb, z_buffer, projector, width, height)
    for spec in BOULDER_SPECS:
        draw_boulder(
            rgb, z_buffer, projector, *spec, width, height)
    for spec in SHRUB_SPECS:
        draw_alpine_scrub(
            rgb, z_buffer, projector, *spec, width, height)
    for spec in PINE_SPECS:
        draw_pine(
            rgb, z_buffer, projector, *spec, width, height)


def draw_car_shadow(rgb, z_buffer, projector, width, height):
    shadows = (
        (1.63, 2.24, 0.014, 0.15, 0.34, -0.53),
        (1.50, 2.04, 0.017, 0.19, 0.30, -0.47),
        (1.34, 1.87, 0.020, 0.25, 0.24, -0.39),
    )
    for half_x, half_z, y, alpha, offset_x, offset_z in shadows:
        polygon = (
            (offset_x - half_x, y, offset_z - half_z),
            (offset_x + half_x, y, offset_z - half_z),
            (offset_x + half_x, y, offset_z + half_z),
            (offset_x - half_x, y, offset_z + half_z),
        )
        rasterize_polygon(
            rgb, z_buffer, projector, polygon, (17, 22, 25),
            width, height, alpha=alpha)


def draw_scene_rgb332(angle, width=SOURCE_W, height=SOURCE_H):
    projector = SceneProjector(angle, width, height)
    rgb = bytearray(sky_background(width, height))
    z_buffer = [math.inf] * (width * height)
    draw_ground(rgb, z_buffer, projector, width, height)
    draw_environment_details(rgb, z_buffer, projector, width, height)
    draw_car_shadow(rgb, z_buffer, projector, width, height)

    for surface in CAR_SURFACES:
        polygon, color = surface[:2]
        uv = surface[2] if len(surface) >= 3 else None
        texture = surface[3] if len(surface) >= 4 else None
        if len(polygon) < 3:
            continue
        face_cross = cross(
            subtract(polygon[1], polygon[0]),
            subtract(polygon[2], polygon[0]))
        length = math.sqrt(sum(value * value for value in face_cross))
        if length < 0.000001:
            continue
        normal = tuple(value / length for value in face_cross)
        center = tuple(sum(point[index] for point in polygon) / len(polygon)
                       for index in range(3))
        view_direction = normalize(subtract(projector.eye, center))
        if dot(normal, view_direction) < 0:
            normal = tuple(-value for value in normal)
        light_direction = normalize(subtract(LIGHT_POSITION, center))
        diffuse = max(0.0, dot(normal, light_direction))
        lighting = 0.42 + 0.52 * diffuse
        half_direction = normalize(tuple(
            light_direction[index] + view_direction[index] for index in range(3)))
        shininess = 48 if texture is PAINT_SURFACE_TEXTURE else \
                    84 if texture is GLASS_SURFACE_TEXTURE else \
                    30 if texture is METAL_SURFACE_TEXTURE else 12
        specular_scale = 0.30 if texture is PAINT_SURFACE_TEXTURE else \
                         0.38 if texture is GLASS_SURFACE_TEXTURE else \
                         0.22 if texture is METAL_SURFACE_TEXTURE else 0.08
        specular = specular_scale * max(0.0, dot(normal, half_direction)) ** shininess
        if texture is None:
            color = shade(color, lighting)
            lighting = 1.0
        rasterize_polygon(
            rgb, z_buffer, projector, polygon, color, width, height,
            uv=uv, texture=texture, lighting=lighting, specular=specular)

    packed = bytearray(width * height)
    for index in range(len(packed)):
        offset = index * 3
        packed[index] = rgb332(rgb[offset], rgb[offset + 1], rgb[offset + 2])
    return bytes(packed)


def fill_rgb_rectangle(frame, x, y, width, height, color):
    row = bytes(color) * width
    for py in range(max(0, y), min(VIDEO_H, y + height)):
        start = (py * VIDEO_W + max(0, x)) * 3
        frame[start:start + width * 3] = row[:width * 3]


def draw_text_rgb(frame, x, y, text, color, scale=1):
    for character in text.upper():
        rows = ROWS.get(character, ROWS["?"])
        for row, bits in enumerate(rows):
            for column in range(5):
                if bits & (1 << (4 - column)):
                    for dy in range(scale):
                        for dx in range(scale):
                            px, py = x + column * scale + dx, y + row * scale + dy
                            if 0 <= px < VIDEO_W and 0 <= py < VIDEO_H:
                                offset = (py * VIDEO_W + px) * 3
                                frame[offset:offset + 3] = bytes(color)
        x += 6 * scale


def ppm_payload(ppm):
    header, width, height, payload = ppm.split(b"\n", 3)
    if header != b"P6" or width != f"{FRAME_W} {FRAME_H}".encode("ascii") or height != b"255":
        raise ValueError("unexpected native guest PPM header")
    return payload


def compose_dashboard(native_ppm, receipt, frame_count):
    native = ppm_payload(native_ppm)
    rail = bytearray([0, 0, 0] * (VIDEO_W * VIDEO_H))
    for y in range(VIDEO_H):
        source_row = (y // 3) * FRAME_W * 3
        for source_x in range(FRAME_W):
            pixel = native[source_row + source_x * 3:source_row + source_x * 3 + 3]
            destination = (y * VIDEO_W + source_x * 3) * 3
            rail[destination:destination + 9] = pixel * 3
    fill_rgb_rectangle(rail, VIEWPORT_W, 0, VIDEO_W - VIEWPORT_W, VIDEO_H, (9, 14, 22))
    fill_rgb_rectangle(rail, VIEWPORT_W, 0, 3, VIDEO_H, (54, 92, 122))

    white = (232, 239, 246)
    muted = (111, 130, 151)
    accent = (247, 89, 54)
    green = (92, 224, 146)
    rail_x = VIEWPORT_W + 18
    draw_text_rgb(rail, rail_x, 20, "8X SH2 LIVE", white, 2)
    draw_text_rgb(rail, rail_x, 44, "SATURN 320X240", accent, 2)
    draw_text_rgb(
        rail, rail_x, 76,
        f"FRAME {receipt['frame'] + 1:03d}/{frame_count:03d}", muted, 2)
    draw_text_rgb(
        rail, rail_x, 102,
        f"ANGLE {math.degrees(receipt['angle_radians']):05.1f} DEG", muted)
    draw_text_rgb(
        rail, rail_x, 116,
        f"MODEL {receipt['modeled_fps']:05.2f} FPS", green, 2)
    draw_text_rgb(
        rail, rail_x, 140,
        f"FRAME {receipt['guest_frame_ns'] / 1_000_000:05.2f} MS / 33.33",
        white)

    cpu_start = 174
    instructions = list(receipt["cpu_instructions"].values())
    maximum = max(instructions)
    colors = (
        (244, 74, 51), (243, 134, 54), (238, 192, 70), (110, 202, 92),
        (62, 191, 180), (67, 151, 229), (119, 105, 232), (212, 96, 190),
    )
    for index, (cpu_id, count) in enumerate(receipt["cpu_instructions"].items()):
        y = cpu_start + index * 40
        short = "M" if cpu_id == CPU_IDS[0] else "S" if cpu_id == CPU_IDS[1] else str(index)
        draw_text_rgb(rail, rail_x, y, f"CPU {short}  {count / 1000:06.1f}K", white)
        fill_rgb_rectangle(rail, rail_x, y + 13, 274, 8, (31, 42, 55))
        fill_rgb_rectangle(
            rail, rail_x, y + 13, max(4, int(274 * count / maximum)), 8,
            colors[index])

    memory_y = 506
    draw_text_rgb(rail, rail_x, memory_y, "SHARED WORK RAM", accent, 2)
    draw_text_rgb(
        rail, rail_x, memory_y + 28,
        f"READ  {receipt['memory_reads']:>9,}", white)
    draw_text_rgb(
        rail, rail_x, memory_y + 43,
        f"WRITE {receipt['memory_writes']:>9,}", white)
    draw_text_rgb(
        rail, rail_x, memory_y + 58,
        f"HIGH  0X{receipt['memory_high_water']:06X}", white)
    fill_rgb_rectangle(rail, rail_x, memory_y + 77, 274, 10, (31, 42, 55))
    fill_rgb_rectangle(
        rail, rail_x, memory_y + 77,
        int(274 * receipt["memory_high_water"] / RAM_SIZE), 10, green)
    draw_text_rgb(
        rail, rail_x, memory_y + 96,
        f"{receipt['memory_high_water'] / 1024:03.0f} / 1024 KIB USED",
        muted)

    footer_y = 628
    draw_text_rgb(rail, rail_x, footer_y, "FILTER 3X3 / 4 SAMPLE", white)
    draw_text_rgb(rail, rail_x, footer_y + 14, "CAR REGION 200X140", muted)
    draw_text_rgb(
        rail, rail_x, footer_y + 28, f"CAR {receipt['car_quads']} QUADS / {receipt['car_polygons']} FACES",
        muted)
    draw_text_rgb(
        rail, rail_x, footer_y + 42,
        f"KEY LIGHT {LIGHT_POSITION[0]:.1f},{LIGHT_POSITION[1]:.1f},{LIGHT_POSITION[2]:.1f}",
        muted)
    draw_text_rgb(rail, rail_x, footer_y + 56, "NATIVE VIEW 320X240 -> 3X", muted)
    progress = (receipt["frame"] + 1) / frame_count
    fill_rgb_rectangle(rail, rail_x, 700, 274, 8, (31, 42, 55))
    fill_rgb_rectangle(rail, rail_x, 700, int(274 * progress), 8, accent)
    return (
        f"P6\n{VIDEO_W} {VIDEO_H}\n255\n".encode("ascii") + bytes(rail))


def header_bytes():
    header = bytearray(0x100)
    struct.pack_into(
        ">12I", header, 0, int.from_bytes(b"8SH2", "big"), 2,
        SOURCE_W, SOURCE_H, FRAME_W, FRAME_H, FILTER_X, FILTER_Y,
        FILTER_W, FILTER_H, TARGET_FPS, TARGET_FRAME_NS)
    return bytes(header)


def write_images(api, destination, code_paths, source_path, background_path,
                 lut_path, header_path):
    images = [
        dict(target_id=RAM_ID, path=source_path, offset=SOURCE_OFFSET),
        dict(target_id=RAM_ID, path=background_path, offset=BACKGROUND_OFFSET),
        dict(target_id=RAM_ID, path=lut_path, offset=LUT_OFFSET),
        dict(target_id=RAM_ID, path=header_path, offset=HEADER_OFFSET),
    ]
    for worker_id, (cpu_id, code_path) in enumerate(zip(CPU_IDS, code_paths)):
        images.append(dict(
            target_id=RAM_ID,
            path=code_path,
            offset=worker_id * CODE_STRIDE,
            cpu_id=cpu_id,
            entry_pc=RAM_BASE + worker_id * CODE_STRIDE,
            init_sp=RAM_BASE + RAM_SIZE - (worker_id + 1) * 0x1000,
        ))
    return api.write_images(destination, BOARD, images)


def capture_frame(api, work, frame_index, frame_count, *, ticks, timeout_ms):
    frame_dir = work / f"job-{frame_index:04d}"
    frame_dir.mkdir()
    angle = -0.75 + 2 * math.pi * frame_index / frame_count
    source = draw_scene_rgb332(angle, SOURCE_W, SOURCE_H)
    background = native_reference(source)
    expected = reference_filter(source, background)
    source_path = frame_dir / "source.rgb332"
    background_path = frame_dir / "background.rgb332"
    lut_path = frame_dir / "rgb332-expanded.lut"
    header_path = frame_dir / "header.bin"
    source_path.write_bytes(source)
    background_path.write_bytes(background)
    lut_path.write_bytes(expanded_lut_bytes())
    header_path.write_bytes(header_bytes())
    manifest = frame_dir / "images.json"
    write_images(api, manifest, (work / f"worker-{i}.bin" for i in range(8)),
                 source_path, background_path, lut_path, header_path)
    evidence = frame_dir / "evidence"
    result = api.run(
        BOARD, manifest, ticks=ticks, timeout_ms=timeout_ms,
        until_publication=1, evidence=evidence,
        inspect=((RAM_ID, DONE_OFFSET, 8), (RAM_ID, COUNTERS_OFFSET, 96)),
    )
    if result["status"] != "publication_limit" or result["video"]["published_frames"] != 1:
        raise RuntimeError(f"frame {frame_index} stopped at {result['status']}")
    if set(result["masters"]) != set(CPU_IDS):
        raise RuntimeError(f"frame {frame_index} did not execute all eight SH-2 instances")
    if any(bytes.fromhex(item["bytes"]) != bytes(8 * [1]) for item in result["inspections"][:1]):
        raise RuntimeError(f"frame {frame_index} did not complete all eight worker rows")
    actual = (evidence / "frame.ppm").read_bytes()
    reference = ppm_bytes(expected)
    if actual != reference:
        mismatch = next((i for i, pair in enumerate(zip(actual, reference)) if pair[0] != pair[1]),
                        min(len(actual), len(reference)))
        raise RuntimeError(
            f"frame {frame_index} differs from the software reference at byte {mismatch} "
            f"({actual[mismatch:mismatch + 8].hex()} != {reference[mismatch:mismatch + 8].hex()})")
    receipt = {
        "frame": frame_index,
        "angle_radians": angle,
        "status": result["status"],
        "ticks_completed": result["ticks_completed"],
        "guest_frame_ns": result["video"]["last_publish_ns"],
        "modeled_fps": 1_000_000_000 / result["video"]["last_publish_ns"],
        "published_frames": result["video"]["published_frames"],
        "source_sha256": sha256_bytes(source),
        "frame_sha256": hashlib.sha256(actual).hexdigest(),
        "done": bytes.fromhex(result["inspections"][0]["bytes"]).hex(),
        "cpu_instructions": {
            cpu_id: result["masters"][cpu_id]["instructions"] for cpu_id in CPU_IDS
        },
        "car_quads": CAR_QUAD_COUNT,
        "car_polygons": CAR_POLYGON_COUNT,
        "memory_reads": result["memory_banks"][RAM_ID]["reads"],
        "memory_writes": result["memory_banks"][RAM_ID]["writes"],
        "memory_high_water": result["memory_banks"][RAM_ID]["high_water_written_offset"],
    }
    if result["video"]["last_publish_ns"] > TARGET_FRAME_NS:
        raise RuntimeError(
            f"frame {frame_index} exceeded the 30fps modeled budget: "
            f"{result['video']['last_publish_ns']} > {TARGET_FRAME_NS} ns")
    (frame_dir / "result.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return actual, receipt


def resolve_ffmpeg(candidate):
    if candidate:
        path = Path(candidate).resolve(strict=True)
    else:
        found = shutil.which("ffmpeg")
        if not found:
            return None
        path = Path(found)
    subprocess.run([str(path), "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    return path


def render_video(ffmpeg, frames, destination, fps):
    command = [
        str(ffmpeg), "-y", "-v", "error",
        "-framerate", str(fps),
        "-start_number", "0",
        "-i", str(frames / "frame_%04d.ppm"),
        "-c:v", "libx264", "-preset", "medium", "-crf", "17",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(destination),
    ]
    subprocess.run(command, check=True)
    return command


def boot_hush_api(executable):
    sdk_value = os.environ.get("BOOTHUSH_SDK")
    if sdk_value:
        sdk = Path(sdk_value).resolve(strict=True)
    else:
        source = os.environ.get("BOOTHUSH_SOURCE")
        if not source:
            raise RuntimeError(
                "Set BOOTHUSH_SDK to the patched BootHush SDK directory")
        sdk = Path(source).resolve(strict=True) / "sdk"
    if str(sdk) not in sys.path:
        sys.path.insert(0, str(sdk))
    from boothush import BootHush

    return BootHush(executable)


def run_demo(executable, output, *, frames, fps, ticks, timeout_ms, ffmpeg=None, make_video=True):
    if fps != TARGET_FPS:
        raise ValueError(f"this demo's modeled playback contract requires {TARGET_FPS} fps")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    api = boot_hush_api(executable)
    frame_output = output / "frames"
    frame_output.mkdir()
    video_output = output / "video_frames"
    video_output.mkdir()
    work = output / "guest"
    work.mkdir()
    code_paths = []
    code_sha256 = {}
    for worker_id in range(8):
        code_path = work / f"worker-{worker_id}.bin"
        code = build_filter_worker(worker_id)
        code_path.write_bytes(code)
        code_paths.append(code_path)
        code_sha256[CPU_IDS[worker_id]] = sha256_bytes(code)
    receipts = []
    for frame_index in range(frames):
        frame, receipt = capture_frame(
            api, work, frame_index, frames, ticks=ticks, timeout_ms=timeout_ms)
        (frame_output / f"frame_{frame_index:04d}.ppm").write_bytes(frame)
        dashboard = compose_dashboard(frame, receipt, frames)
        (video_output / f"frame_{frame_index:04d}.ppm").write_bytes(dashboard)
        receipts.append(receipt)
        print(
            f"Captured {frame_index + 1}/{frames}: {receipt['modeled_fps']:.2f} modeled fps, "
            f"{receipt['ticks_completed']} dispatches")
    command = None
    video = None
    if make_video:
        ffmpeg = resolve_ffmpeg(ffmpeg)
        if ffmpeg is None:
            raise RuntimeError("FFmpeg is required for MP4 output; use --no-video for PPM evidence only")
        video = output / "eight-sh2-car-demo.mp4"
        command = render_video(ffmpeg, video_output, video, fps)
    receipt = {
        "schema_version": "boothush.eight_sh2_car_capture.v4",
        "board": str(BOARD.relative_to(ROOT)),
        "board_lock_sha256": api.validate(BOARD)["lock_sha256"],
        "executable": str(Path(executable).resolve()),
        "executable_sha256": sha256_file(executable),
        "script_sha256": sha256_file(Path(__file__)),
        "shared_layout_sha256": sha256_file(ROOT / "src" / "shared" / "layout.py"),
        "worker_source_sha256": sha256_file(ROOT / "src" / "workers" / "filter.py"),
        "font_source_sha256": sha256_file(
            ROOT / "assets" / "diagnostic_font.py"),
        "cpu_ids": list(CPU_IDS),
        "worker_code_sha256": code_sha256,
        "frame_count": frames,
        "fps": fps,
        "target_fps": TARGET_FPS,
        "video_resolution": [VIDEO_W, VIDEO_H],
        "viewport_resolution": [VIEWPORT_W, VIEWPORT_H],
        "native_resolution": [FRAME_W, FRAME_H],
        "filtered_region": [FILTER_X, FILTER_Y, FILTER_W, FILTER_H],
        "software_routines": ["fixed_footprint_bilinear_rgb332", "four_sample_box_msaa"],
        "scene_routines": [
            "near_plane_polygon_clip", "z_buffer_car", "perspective_uv_floor",
            "mountain_summit_rings", "procedural_atmospheric_sky",
            "snow_capped_distant_ranges", "alpine_summit_detail",
            "winding_summit_trail", "soft_car_shadow",
            "perspective_uv_car", "point_key_light_specular",
        ],
        "sky_sha256": sha256_bytes(sky_background(SOURCE_W, SOURCE_H)),
        "floor_texture_sha256": sha256_bytes(FLOOR_TEXTURE),
        "snow_rock_texture_sha256": sha256_bytes(SNOW_ROCK_TEXTURE),
        "trail_texture_sha256": sha256_bytes(TRAIL_TEXTURE),
        "paint_texture_sha256": sha256_bytes(PAINT_TEXTURE),
        "glass_texture_sha256": sha256_bytes(GLASS_TEXTURE),
        "metal_texture_sha256": sha256_bytes(METAL_TEXTURE),
        "light_position": list(LIGHT_POSITION),
        "environment": {
            "mountain_segments": MOUNTAIN_SEGMENTS,
            "terrain_rings": len(TERRAIN_RADII),
            "distant_segments": DISTANT_SEGMENTS,
            "distant_ranges": len(DISTANT_MOUNTAIN_LAYERS),
            "boulders": len(BOULDER_SPECS),
            "shrubs": len(SHRUB_SPECS),
            "pines": len(PINE_SPECS),
            "trail_segments": len(SUMMIT_TRAIL) - 1,
        },
        "car_quad_count": CAR_QUAD_COUNT,
        "car_polygon_count": CAR_POLYGON_COUNT,
        "frames": receipts,
        "video": str(video) if video else None,
        "video_sha256": sha256_file(video) if video else None,
        "video_command": list(map(str, command)) if command else None,
    }
    (output / "capture-receipt.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt
