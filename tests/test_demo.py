"""Deterministic eight-SH-2 bilinear and anti-aliasing guest test."""
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.main import demo


class EightSh2CarTests(unittest.TestCase):
    def test_fixed_bilinear_reference_channels_and_lookup(self):
        source = bytearray(demo.SOURCE_W * demo.SOURCE_H)
        source[demo.SOURCE_W + 1] = demo.pack_channels(4, 5, 2)
        self.assertEqual(demo.filtered_rgb332(source, 0, 0),
                         demo.pack_channels(1, 1, 1))
        pixel = demo.pack_channels(7, 6, 3)
        lookup = demo.expanded_lut_bytes()
        self.assertEqual(
            struct.unpack_from(">I", lookup, pixel * 4)[0],
            (7 << 16) | (6 << 8) | 3)

    def test_near_plane_clip_and_depth_buffer_are_stable(self):
        projector = demo.SceneProjector(-0.75, 320, 240)

        def camera_point(x, y, z):
            return tuple(
                projector.eye[axis] + projector.right[axis] * x +
                projector.up[axis] * y + projector.forward[axis] * z
                for axis in range(3))

        polygon = [
            camera_point(-2, -1, -1),
            camera_point(2, -1, -1),
            camera_point(2, -1, 3),
            camera_point(-2, -1, 3),
        ]
        uv = [(0, 0), (1, 0), (1, 1), (0, 1)]
        clipped = demo.clip_polygon_near(projector, polygon, uv)
        self.assertGreaterEqual(len(clipped), 3)
        self.assertTrue(all(point[2] >= 0.15 - 1e-9 for point, _ in clipped))
        self.assertTrue(all(attribute is not None for _, attribute in clipped))

        rgb = bytearray(4 * 4 * 3)
        depth = [float("inf")] * 16
        demo.rasterize_triangle(
            rgb, depth, ((0, 0, 3), (4, 0, 3), (0, 4, 3)),
            None, (255, 0, 0), 4, 4)
        demo.rasterize_triangle(
            rgb, depth, ((0, 0, 1), (4, 0, 1), (0, 4, 1)),
            None, (0, 0, 255), 4, 4)
        self.assertEqual(rgb[3:6], b"\x00\x00\xff")

    def test_floor_texture_is_deterministic_and_nonuniform(self):
        self.assertEqual(len(demo.FLOOR_TEXTURE), demo.FLOOR_TEXTURE_SIZE ** 2 * 3)
        self.assertEqual(len(demo.SNOW_ROCK_TEXTURE), len(demo.FLOOR_TEXTURE))
        self.assertEqual(len(demo.TRAIL_TEXTURE), len(demo.FLOOR_TEXTURE))
        self.assertNotEqual(demo.sample_texture(demo.FLOOR_SURFACE_TEXTURE, 0, 0),
                            demo.sample_texture(demo.FLOOR_SURFACE_TEXTURE, 0.15, 0.15))
        scene = demo.draw_scene_rgb332(0.37, 64, 48)
        self.assertEqual(scene, demo.draw_scene_rgb332(0.37, 64, 48))
        self.assertGreater(len(set(scene)), 10)

    def test_atmosphere_and_alpine_details_are_deterministic(self):
        sky = demo.sky_background(96, 72)
        self.assertEqual(sky, demo.sky_background(96, 72))
        self.assertGreater(len(set(zip(sky[0::3], sky[1::3], sky[2::3]))), 20)
        self.assertGreaterEqual(len(demo.DISTANT_MOUNTAIN_LAYERS), 3)
        self.assertGreaterEqual(len(demo.SUMMIT_TRAIL), 4)
        self.assertGreaterEqual(len(demo.BOULDER_SPECS), 6)
        self.assertGreaterEqual(len(demo.SHRUB_SPECS), 6)
        self.assertGreaterEqual(len(demo.PINE_SPECS), 2)
        self.assertTrue(any(
            demo.terrain_has_snow(ring, segment)
            for ring in range(len(demo.TERRAIN_RADII))
            for segment in range(demo.MOUNTAIN_SEGMENTS)))

    def test_sports_car_doubles_quads_and_uses_uv_materials(self):
        self.assertEqual(demo.CAR_QUAD_COUNT, 252)
        self.assertGreater(demo.CAR_QUAD_COUNT, 2 * 75)
        textured = [surface for surface in demo.CAR_SURFACES if len(surface) >= 4]
        self.assertGreaterEqual(len(textured), 100)
        self.assertTrue(all(len(surface[2]) == len(surface[0]) for surface in textured))
        self.assertIn(demo.PAINT_SURFACE_TEXTURE, {surface[3] for surface in textured})
        self.assertIn(demo.GLASS_SURFACE_TEXTURE, {surface[3] for surface in textured})
        self.assertIn(demo.METAL_SURFACE_TEXTURE, {surface[3] for surface in textured})
        self.assertLess(demo.body_dimensions(2.08)[0], demo.body_dimensions(0)[0])
        self.assertLess(demo.body_dimensions(2.08)[2], demo.body_dimensions(0)[2])
        self.assertGreater(demo.LIGHT_POSITION[1], 0)

    def test_mountain_summit_descends_around_flat_pad(self):
        summit = [demo.mountain_vertex(4.4, 0.0, segment, 1)
                  for segment in range(demo.MOUNTAIN_SEGMENTS)]
        self.assertTrue(all(abs(point[1]) < 1e-9 for point in summit))
        outer = [demo.mountain_vertex(70.0, -32.0, segment, 5)
                 for segment in range(demo.MOUNTAIN_SEGMENTS)]
        self.assertTrue(all(point[1] < -27.0 for point in outer))
        self.assertEqual(len(demo.TERRAIN_LEVELS), len(demo.TERRAIN_RADII))
        self.assertEqual(demo.TERRAIN_LEVELS[0], 0.0)
        self.assertLess(demo.TERRAIN_LEVELS[-1], -50.0)

    def test_workers_are_bounded_and_distinct(self):
        workers = [demo.build_filter_worker(index) for index in range(8)]
        self.assertTrue(all(len(worker) < demo.CODE_STRIDE for worker in workers))
        self.assertEqual(len(set(workers)), 8)
        self.assertGreaterEqual(min(map(len, workers)), 400)

    def test_one_frame_matches_reference_on_all_eight_processors(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("BOOTHUSH_TEST_TMP")) as temporary:
            output = Path(temporary) / "capture"
            receipt = demo.run_demo(
                os.environ["BOOTHUSH_EXE"], output, frames=1, fps=demo.TARGET_FPS,
                ticks=5000000, timeout_ms=60000, make_video=False)
            self.assertEqual(receipt["board_lock_sha256"],
                             "12b79e395b053faf0eb7694cfe29e62fd4bf7acc25fb7ba0e1a65b663664611b")
            self.assertEqual(
                receipt["schema_version"], "boothush.eight_sh2_car_capture.v4")
            self.assertGreaterEqual(receipt["car_quad_count"], 152)
            self.assertIn("mountain_summit_rings", receipt["scene_routines"])
            self.assertIn("procedural_atmospheric_sky", receipt["scene_routines"])
            self.assertIn("snow_capped_distant_ranges", receipt["scene_routines"])
            self.assertIn("alpine_summit_detail", receipt["scene_routines"])
            self.assertIn("point_key_light_specular", receipt["scene_routines"])
            self.assertIn("perspective_uv_car", receipt["scene_routines"])
            self.assertEqual(
                receipt["environment"]["mountain_segments"],
                demo.MOUNTAIN_SEGMENTS)
            self.assertEqual(
                receipt["environment"]["terrain_rings"],
                len(demo.TERRAIN_RADII))
            frame = receipt["frames"][0]
            self.assertEqual(frame["done"], "0101010101010101")
            self.assertEqual(frame["status"], "publication_limit")
            self.assertGreaterEqual(frame["car_quads"], 152)
            self.assertLessEqual(frame["guest_frame_ns"], demo.TARGET_FRAME_NS)
            self.assertGreaterEqual(frame["modeled_fps"], demo.TARGET_FPS)
            self.assertEqual(set(frame["cpu_instructions"]), set(demo.CPU_IDS))
            self.assertGreater(min(frame["cpu_instructions"].values()), 400000)
            native_path = output / "frames" / "frame_0000.ppm"
            video_path = output / "video_frames" / "frame_0000.ppm"
            self.assertTrue(native_path.is_file())
            self.assertTrue(video_path.is_file())
            native = demo.ppm_payload(native_path.read_bytes())
            dashboard = video_path.read_bytes()
            self.assertTrue(dashboard.startswith(b"P6\n1280 720\n255\n"))
            presentation = dashboard.split(b"\n", 3)[3]
            self.assertEqual(
                presentation[:3],
                native[:3])


if __name__ == "__main__":
    unittest.main()
