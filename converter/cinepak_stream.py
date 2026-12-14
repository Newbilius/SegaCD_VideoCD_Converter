"""Palette ordering and CD read demand for the Sega CD Cinepak converter."""

from bisect import bisect_left
from pathlib import Path
import struct


SECTOR_SIZE = 2048
CD_BYTES_PER_SECOND = 75 * SECTOR_SIZE
TARGET_BYTES_PER_SECOND = 120_000
RING_BYTES = 64 * 1024
MAX_FRAME_BYTES = 16 * 1024
BURST_BYTES = 48 * 1024


def align_palette(colors, pixels, old_colors, old_used, old_pixels):
    import numpy as np

    used = set(np.unique(pixels)) - {0}
    slots_by_color = {old_colors[slot]: slot for slot in old_used}
    mapping = {0: 0}
    for slot in sorted(used):
        if colors[slot] in slots_by_color:
            mapping[slot] = slots_by_color[colors[slot]]

    free = set(range(1, 16)).difference(mapping.values())
    unassigned = used - mapping.keys()
    if unassigned:
        # For new colors prefer indices already used at the same positions.
        counts = np.bincount((pixels * 16 + old_pixels).ravel(), minlength=256)
        choices = sorted(
            (-counts[slot * 16 + dest], slot, dest)
            for slot in unassigned for dest in free
        )
        for _, slot, dest in choices:
            if slot in unassigned and dest in free:
                mapping[slot] = dest
                unassigned.remove(slot)
                free.remove(dest)

    new_colors = [0] * 16
    lookup = np.zeros(16, dtype=np.uint8)
    for slot, dest in mapping.items():
        lookup[slot] = dest
        new_colors[dest] = colors[slot]
    return new_colors, set(mapping.values()) - {0}, lookup[pixels]


def stabilize_palettes(frames, palette_count=1):
    """Keep each palette's indices aligned across its video buffer."""
    import numpy as np

    buffers = [None, None]
    for index, frame in enumerate(frames):
        tile_path = frame.with_suffix(".png.bin")
        palette_path = frame.with_name(f"paldata{frame.name}.bin")
        packed = np.frombuffer(tile_path.read_bytes(), dtype=np.uint8)
        pixels = np.empty(packed.size * 2, dtype=np.uint8)
        pixels[::2], pixels[1::2] = packed >> 4, packed & 15
        pixels = pixels.reshape(-1, 64)
        colors = list(struct.iter_unpack(">16H", palette_path.read_bytes()))
        banks = np.zeros(len(pixels), dtype=np.uint8)
        if palette_count == 2:
            palette_map = frame.with_name(f"palmap{frame.name}.bin").read_bytes()
            packed_map = np.frombuffer(palette_map, dtype=np.uint8)
            banks = ((packed_map[:, None] >> [6, 4, 2, 0]) & 3).ravel()[:len(pixels)]

        buffer = index % 2
        reference = buffers[buffer] or buffers[1 - buffer]
        used = []
        for bank in range(palette_count):
            selected = banks == bank
            if reference is None or not selected.any():
                used.append(set(np.unique(pixels[selected])) - {0})
                continue
            old_colors, old_used, old_pixels = reference
            colors[bank], bank_used, pixels[selected] = align_palette(
                colors[bank], pixels[selected], old_colors[bank], old_used[bank], old_pixels[selected],
            )
            used.append(bank_used)
        if reference is not None:
            flat = pixels.ravel()
            tile_path.write_bytes(((flat[::2] << 4) | flat[1::2]).tobytes())
            palette_path.write_bytes(b"".join(struct.pack(">16H", *bank) for bank in colors))
        buffers[buffer] = colors, used, pixels


def sector_start(offset):
    return offset // SECTOR_SIZE * SECTOR_SIZE


def sector_end(offset):
    return sector_start(offset + SECTOR_SIZE - 1)


def report_stream(path: Path, expected_frames, warn_on_budget):
    """Measure actual STAB sizes, timestamps and sector demand before making an ISO."""
    with path.open("rb") as stream:
        header = stream.read(52)
        if len(header) != 52 or header[:4] != b"FILM" or header[36:40] != b"STAB":
            raise ValueError("Invalid Sega CD Cinepak header")
        data_start, = struct.unpack_from(">I", header, 4)
        base_rate, entries = struct.unpack_from(">II", header, 44)
        table = stream.read(entries * 16)
    if len(table) != entries * 16 or data_start != 52 + len(table) + 16 or not base_rate:
        raise ValueError("Invalid Cinepak sample table")

    # Playback timer counts 16,000 samples per base-rate second.
    ticks_per_second = base_rate * 16276 / 16000
    pcm_bytes = offset = longest = oversized = 0
    times, boundaries = [], [data_start]
    last_duration = 0
    rates = (TARGET_BYTES_PER_SECOND, CD_BYTES_PER_SECOND)
    minimum = [sector_start(data_start)] * len(rates)
    deficit = [0] * len(rates)
    burst = 0
    min_payload = 0
    for start, size, tick, duration in struct.iter_unpack(">IIII", table):
        if start != offset:
            raise ValueError("Non-contiguous Cinepak sample data")
        offset += size
        if tick == 0xFFFFFFFF:
            pcm_bytes += size
            continue
        time = tick / ticks_per_second
        if times and time < times[-1]:
            raise ValueError("Cinepak sample timestamps are out of order")
        end = data_start + offset
        times.append(time)
        boundaries.append(end)
        last_duration = duration
        longest = max(longest, size)
        oversized += size > MAX_FRAME_BYTES
        for i, rate in enumerate(rates):
            credit = time * rate
            deficit[i] = max(deficit[i], sector_end(end) - credit - minimum[i])
            minimum[i] = min(minimum[i], sector_start(end) - credit)
        payload = offset - time * TARGET_BYTES_PER_SECOND
        burst = max(burst, payload - min_payload)
        min_payload = min(min_payload, payload)

    if len(times) != expected_frames or not times or data_start + offset != path.stat().st_size:
        raise ValueError("Cinepak sample table does not match the assembled movie")
    duration = times[-1] + last_duration / ticks_per_second
    if duration <= 0:
        raise ValueError("Cinepak duration is too short for the player timer")
    peak = max(
        sector_end(boundaries[bisect_left(times, time + 1, i + 1)]) - sector_start(boundaries[i])
        for i, time in enumerate(times)
    )
    print(
        f"CD stream: {offset / duration / 1000:.1f} kB/s total "
        f"({pcm_bytes / duration / 1000:.1f} PCM), "
        f"peak {peak / 1000:.1f} kB in 1 s (whole sectors)\n"
        f"Largest frame: {longest:,} B; {oversized} above 16 KiB\n"
        f"Peak read-ahead demand: {deficit[0] / 1024:.1f} KiB at 120 kB/s, "
        f"{deficit[1] / 1024:.1f} KiB at 1x (64 KiB reference ring)",
        flush=True,
    )
    if warn_on_budget and (oversized or burst > BURST_BYTES + 0.01 or deficit[1] > RING_BYTES):
        print("Warning: this stream exceeds the playback budget and may stutter.", flush=True)
    if warn_on_budget and oversized:
        print("Warning: frames above 16 KiB may cause playback errors at CD ring boundaries.", flush=True)
