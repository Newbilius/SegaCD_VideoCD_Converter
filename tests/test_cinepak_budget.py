"""Regression checks for the decoded tile state used by budgeted frames."""

from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "converter"))
from convert import SOURCE, init_frame_worker, prepare_frame, tool_environment
from cinepak_stream import BURST_BYTES, stabilize_palettes


class BudgetedFrames(unittest.TestCase):
    def setUp(self):
        self.env = tool_environment()
        self.perl = shutil.which("perl", path=self.env["PATH"])
        if self.perl is None:
            self.skipTest("Perl is required to exercise the frame encoder")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def encode(self, frames, plan=None, allow_overrun=False, palette_maps=None):
        palette = struct.pack(">16H", *(color * 2 for color in range(8)), *([0] * 8))
        if palette_maps is not None:
            palette += struct.pack(">16H", 0, 0, 0xEEE, *([0] * 13))
        for i, tiles in enumerate(frames):
            name = f"image{i:05}.png.bin"
            (self.work / name).write_bytes(tiles)
            (self.work / f"paldata{name}").write_bytes(palette)
            if palette_maps is not None:
                (self.work / f"palmap{name}").write_bytes(palette_maps[i])
        command = [self.perl, SOURCE / "scdcinepakencodeframe", "-tilesglob=image*.png.bin"]
        if palette_maps is not None:
            command.append("-palettes=2")
        if plan is not None:
            (self.work / "read-plan.txt").write_text(plan, encoding="ascii")
            command.append("-budgetplan=read-plan.txt")
        if allow_overrun:
            command.append("-allowbudgetoverrun")
        run = subprocess.run(command, cwd=self.work, env=self.env, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr.decode(errors="replace"))
        packets = [path.read_bytes() for path in sorted(self.work.glob("cinepaktiledata*.bin"))]
        return packets, run.stdout

    def test_reuse_compares_with_the_pixels_actually_kept_two_frames_ago(self):
        # Frame 2 can keep the first tile in bank 0. Frame 4 must then send it.
        original = random.Random(3).randbytes(32)
        changed = bytes((original[0] ^ 1,)) + original[1:]
        frames = [original, original, changed, original, changed]
        packet_overhead = 12 + 64 + 4
        plan = f"0 0\n1000 0\n2000 {BURST_BYTES - packet_overhead - 12}\n3000 0\n4000 0\n"
        packets, summary = self.encode(frames, plan)
        self.assertIn(b"1 reused tiles", summary)
        self.assertEqual(packets[2], bytes(12))
        self.assertEqual(packets[4][-32:], changed)

    def test_dictionary_approximation_becomes_the_bank_reference(self):
        rng = random.Random(12)
        offsets = (0, 2, 8, 10, 16, 18, 24, 26)
        exact = bytearray(32)
        nearby = bytearray(32)
        for offset in offsets:
            a, b, c, d = (rng.randrange(256) for _ in range(4))
            exact[offset:offset + 2] = bytes((a, b))
            exact[offset + 4:offset + 6] = nearby[offset + 4:offset + 6] = bytes((c, d))
            nearby[offset:offset + 2] = bytes((a ^ 0x10, b))
        frame = exact * 20 + nearby
        # First find the exact encoded size, then require a smaller first frame.
        baseline, _ = self.encode([frame] * 3)
        packed_size = len(baseline[0]) + 12 + 64 + 8
        plan = f"0 {BURST_BYTES - packed_size + 1}\n1000 0\n2000 0\n"
        packets, summary = self.encode([frame] * 3, plan)
        self.assertIn(b"1 dictionary approximations", summary)
        self.assertEqual(len(packets[0]), len(baseline[0]) - 24)
        self.assertEqual(packets[2][-32:], nearby)

    def test_budget_overrun_keeps_the_frame_sequence(self):
        tile = random.Random(3).randbytes(32)
        plan = f"0 {BURST_BYTES}\n1000 0\n2000 0\n"
        packets, summary = self.encode([tile] * 3, plan, allow_overrun=True)
        self.assertIn(b"Frames above their playback budget: 1", summary)
        self.assertEqual(len(packets), 3)
        self.assertEqual(packets[0][-32:], tile)
        self.assertEqual(packets[2], bytes(12))

    def test_budget_reuse_uses_the_current_tiles_palette(self):
        old = b"\x11" + random.Random(3).randbytes(31)
        new = b"\x22" + old[1:]
        # Indices 1 and 2 are close in the first palette and black/white in the
        # second. A tile that switches banks must use the current bank's colors.
        plan = f"0 0\n1000 0\n2000 {BURST_BYTES - 92}\n"
        maps = [bytes(4), bytes(4), b"\x40\0\0\0"]
        _, summary = self.encode([old, old, new], plan, True, maps)
        self.assertIn(b"0 reused tiles", summary)
        self.assertIn(b"Frames above their playback budget: 1", summary)

    def test_map_changes_when_all_tiles_are_reused(self):
        init_frame_worker(self.env)
        try:
            import numpy as np
            from wand.image import Image
        except ImportError as error:
            self.skipTest(str(error))

        # Seventeen tiles cross a word boundary. Both banks use 15 colors
        # with identical indices, and one tile moves to the second map word.
        pattern = np.arange(64).reshape(8, 8) % 15
        tile = np.stack((np.zeros_like(pattern), (pattern % 8) * 32,
                         (pattern // 8 + 1) * 32), axis=-1).astype(np.uint8)
        red_tile = tile.copy()
        red_tile[:, :, 0] = 224
        frames = []
        for i, red_position in enumerate((0, 0, 16)):
            frame = self.work / f"image{i:05}.png"
            rgb = np.tile(tile, (1, 17, 1))
            rgb[:, red_position * 8:(red_position + 1) * 8] = red_tile
            with Image.from_array(rgb) as image:
                image.save(filename=str(frame))
            prepare_frame(frame, "none", palettes=2)
            frames.append(frame)
        stabilize_palettes(frames, palette_count=2)
        slots = pattern.ravel() + 1
        expected_tile = ((slots[::2] << 4) | slots[1::2]).astype(np.uint8).tobytes()
        for frame in frames:
            self.assertEqual(frame.with_suffix(".png.bin").read_bytes(), expected_tile * 17)
            colors = struct.unpack(">32H", (self.work / f"paldata{frame.name}.bin").read_bytes())
            self.assertEqual(len(set(colors[1:16] + colors[17:])), 30)
        final_map = self.work / f"palmap{frames[-1].name}.bin"
        self.assertEqual(final_map.read_bytes(), struct.pack(">II", 0, 1 << 30))

        def run(tool, *args, **kwargs):
            return subprocess.run([self.perl, SOURCE / tool, *args], cwd=self.work,
                                  env=self.env, check=True, **kwargs)

        run("scdcinepakencodeframe", "-tilesglob=image*.png.bin", stdout=subprocess.PIPE)
        mux_args = ("scdcinepakencode", "-size=136x8", "-palettes=2")
        assembly = run(*mux_args, stdout=subprocess.PIPE).stdout
        (self.work / "VIDEO.ASM").write_bytes(assembly)
        run("scdasm", "VIDEO.ASM", "VIDEO.CIN", stdout=subprocess.PIPE)
        movie = (self.work / "VIDEO.CIN").read_bytes()
        data_start, = struct.unpack_from(">I", movie, 4)
        offset, size, _, _ = struct.unpack_from(">IIII", movie, 52 + 2 * 16)
        packet = movie[data_start + offset:data_start + offset + size]
        self.assertEqual(packet[:4], b"SM\0\x21")
        self.assertEqual(packet[76:84], final_map.read_bytes())
        self.assertEqual(packet[84:], bytes(16))

        final_map.write_bytes(struct.pack(">II", 0, 2 << 30))
        with self.assertRaises(subprocess.CalledProcessError) as error:
            run(*mux_args, capture_output=True)
        self.assertIn(b"Invalid bank number", error.exception.stderr)


if __name__ == "__main__":
    unittest.main()
