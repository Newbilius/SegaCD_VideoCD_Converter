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
from convert import SOURCE, tool_environment
from cinepak_stream import BURST_BYTES


class BudgetedFrames(unittest.TestCase):
    def setUp(self):
        self.env = tool_environment()
        self.perl = shutil.which("perl", path=self.env["PATH"])
        if self.perl is None:
            self.skipTest("Perl is required to exercise the frame encoder")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def encode(self, frames, plan=None, allow_overrun=False):
        palette = struct.pack(">16H", *(color * 2 for color in range(8)), *([0] * 8))
        for i, tiles in enumerate(frames):
            name = f"image{i:05}.png.bin"
            (self.work / name).write_bytes(tiles)
            (self.work / f"paldata{name}").write_bytes(palette)
        command = [self.perl, SOURCE / "scdcinepakencodeframe", "-tilesglob=image*.png.bin"]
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


if __name__ == "__main__":
    unittest.main()
