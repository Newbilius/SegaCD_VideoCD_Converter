"""Fit two VDP palettes to the 8×8 tiles of a Cinepak frame."""

import numpy as np
from wand.image import Image

from scdimgvdppalette import (
    _remap, apply_ordered_dither, convert_vdp_color_int_to_vdp_color,
    vdp_color_indices,
)


_VDP_COLORS = np.arange(512, dtype=np.int16)
_VDP_RGB = (_VDP_COLORS[:, None] >> [0, 3, 6]) & 7
_DISTANCES = np.sum((_VDP_RGB[:, None] - _VDP_RGB[None, :]) ** 2, axis=2)


def fit_palette(histogram):
    colors = np.flatnonzero(histogram)
    if len(colors) <= 15:
        return colors if len(colors) else np.array([0])

    weights = histogram[colors]
    palette = [colors[weights.argmax()]]
    nearest = _DISTANCES[colors, palette[0]]
    while len(palette) < 15:
        color = colors[(weights * nearest).argmax()]
        palette.append(color)
        nearest = np.minimum(nearest, _DISTANCES[colors, color])

    # Refine the seeds using weighted RGB centroids snapped to the VDP grid.
    for _ in range(4):
        labels = _DISTANCES[np.ix_(colors, palette)].argmin(axis=1)
        for slot in range(len(palette)):
            members = labels == slot
            if members.any():
                rgb = np.rint(np.average(_VDP_RGB[colors[members]], axis=0,
                                         weights=weights[members])).astype(int)
                palette[slot] = rgb @ [1, 8, 64]
    return np.unique(palette)


def select_palettes(histograms):
    totals = histograms.sum(axis=1)
    nonempty = totals > 0
    means = histograms @ _VDP_RGB / np.maximum(totals, 1)[:, None]
    banks = np.zeros(len(histograms), dtype=np.uint8)
    if nonempty.any():
        channel = np.ptp(means[nonempty], axis=0).argmax()
        values = means[nonempty, channel]
        if values.min() == values.max():
            # Tiles of different colors can have the same mean RGB.
            counts = histograms[nonempty]
            values = counts[:, np.ptp(counts, axis=0).argmax()]
        banks[nonempty] = values > (values.min() + values.max()) / 2

    for _ in range(3):
        palettes = [fit_palette(histograms[banks == bank].sum(axis=0)) for bank in range(2)]
        errors = [histograms @ _DISTANCES[:, palette].min(axis=1) for palette in palettes]
        best_banks = (errors[1] < errors[0]).astype(np.uint8)
        tied = (errors[0] == errors[1]) & nonempty
        if not np.array_equal(*palettes):
            best_banks[tied] = banks[tied]
        if np.array_equal(best_banks, banks):
            break
        banks = best_banks
    return palettes, banks


def as_tiles(pixels):
    height, width = pixels.shape[:2]
    channels = pixels.shape[2:]
    grid = pixels.reshape(height // 8, 8, width // 8, 8, *channels)
    return grid.swapaxes(1, 2).reshape(-1, 8, 8, *channels)


def encode_two_palette_frame(frame, dithering):
    with Image(filename=str(frame)) as image:
        rgba = image.export_pixels(channel_map="RGBA", storage="char")
        rgba = np.asarray(rgba, dtype=np.uint8).reshape(image.height, image.width, 4)
    rgb = rgba[:, :, :3]
    tile_colors = as_tiles(vdp_color_indices(rgb))
    opaque = as_tiles(rgba[:, :, 3] >= 13)
    tile_numbers = np.broadcast_to(np.arange(len(tile_colors))[:, None, None], tile_colors.shape)
    histograms = np.bincount((tile_numbers * 512 + tile_colors)[opaque],
                            minlength=len(tile_colors) * 512).reshape(-1, 512)
    palettes, banks = select_palettes(histograms)

    if "x" in dithering:
        tile_colors = as_tiles(vdp_color_indices(apply_ordered_dither(rgb, dithering)))
    indices = np.zeros(tile_colors.shape, dtype=np.uint8)
    for bank, palette in enumerate(palettes):
        selected = banks == bank
        lookup = _DISTANCES[:, palette].argmin(axis=1).astype(np.uint8) + 1
        indices[selected] = lookup[tile_colors[selected]]
        if dithering in ("fs", "r") and len(palette) > 1:
            affinity_rgb = (_VDP_RGB[palette] * 34).astype(np.uint8)[None, :, :]
            rgb_tiles = as_tiles(rgb)
            with Image.from_array(affinity_rgb) as affinity:
                for tile in np.flatnonzero(selected & opaque.any(axis=(1, 2))):
                    with Image.from_array(rgb_tiles[tile]) as image:
                        _remap(image, affinity, dithering)
                        indices[tile] = lookup[vdp_color_indices(np.array(image))]
    indices[~opaque] = 0

    flat = indices.ravel()
    tiles = ((flat[::2] << 4) | flat[1::2]).tobytes()
    colors = b""
    for palette in palettes:
        entries = b"".join(convert_vdp_color_int_to_vdp_color(int(color)) for color in palette)
        colors += (b"\0\0" + entries).ljust(32, b"\0")
    # Each big-endian word holds 16 bank numbers, starting with the high bits.
    bank_groups = np.pad(banks, (0, (-len(banks)) % 16)).reshape(-1, 4)
    palette_map = ((bank_groups << [6, 4, 2, 0]).sum(axis=1).astype(np.uint8)).tobytes()
    return tiles, colors, palette_map
