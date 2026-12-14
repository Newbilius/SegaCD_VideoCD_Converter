#!/usr/bin/env python3
###############################################################################
# Copyright (c) 2011 by bgvanbur
#
# This program is free software; you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation; either version 2 of the License, or (at your
# option) any later version.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program; if not, write to the Free Software Foundation, Inc.,
# 51 Franklin Street, Fifth Floor, Boston, MA  02110-1301, USA.
###############################################################################
# convert images to asm files for megadrive/megacd development
#
# Python port of the Perl "scdimg2tile" tool. It uses Wand (a Python
# binding for ImageMagick) in place of Perl's Image::Magick.
###############################################################################

import os
import re
import struct
import subprocess
import sys

try:
    import numpy
except ImportError:
    sys.stderr.write("This tool requires numpy (pip install numpy)\n")
    raise

try:
    from wand.image import Image
    from wand.color import Color
except ImportError:
    sys.stderr.write("This tool requires Wand + ImageMagick (pip install Wand)\n")
    raise


###############################################################################
# Global state
###############################################################################

output_palette = ''
output_palette_bin = False
output_tiles = ''
output_tiles_bin = False
output_tilemap = ''
output_tilemap_bin = False
output_all_order = ''
output_all_file = ''

palette_file = ''
palette_offset = 0
palette_count = 1

tiles_file = ''
tiles_offset = 0
tiles_count = 0
tiles_compress = 0
tiles_width = 32
tiles_width_shift = 5
tiles_order_plane = True
tiles_reuse = False
tiles_order_mattered = False

tilemap_offset = 0
tilemap_width = 1

comments = True
labels = True
label = ''
magic_pink = False
magic_black = False
grey = False
dither_4x2 = False
dither_2x2 = False
dither_fs = False
dither_r = False

verbosity = 2

# [ 0 3 ]
# [ 2 1 ]
ORDER_DITHER_2X2 = [0, 3, 2, 1]

# [ 0 6 1 7 ]
# [ 4 2 5 3 ]
ORDER_DITHER_4X2 = [0, 6, 1, 7, 4, 2, 5, 3]

img_files = []
colors = []
tiles = []
tilemap_rows = []

palette_data = b''
missing_colors = 0
missing_tiles = 0

tmp_file = 'TMP.BIN'
tmp_file_remove_after_use = True

img = None
img_alpha = False
cache_get_palette_index = {}


###############################################################################
# Helper functions
###############################################################################

def help_and_exit():
    sys.stderr.write('''\
scdimg2tile [options] <imgfiles...>

[description]
  converts images to the Sega VDP format files

[options]
  -asmpal=<file>        output palette to assembly file
  -asmtiles=<file>      output tiles to assembly file
  -asmmap=<file>        output tile map to assembly file
  -binpal=<file>        output palette to binary file
  -bintiles=<file>      output tiles to binary file
  -binmap=<file>        output tile map to binary file
  -asm=<order>,<file>   output palette, tiles, and/or tile map to assembly file
                        <order>=p: palette position in assembly output
                        <order>=t: tiles position in assembly output
                        <order>=m: tile map position in assembly output
                        example: -asm=mt,IMG.ASM outputs tile map then tiles
  -palfile=<file>       specifies the palette
  -paloffset=<#>        palette offset of the first palette in the palette file
  -palbyteoffset=<#>    byte offset of the first palette in the palette file
  -tilesfile=<file>     specifies the tiles
  -tilesoffset=<#>      tile offset of the first tile in the tiles file
  -tilesbyteoffset=<#>  byte offset of the first tile in the tiles file
  -tilescount=<#>       specifies the number of tiles in use
  -tilescompress=<#>    compresses the tiles for reduced colors
                        <#>=0: no compression (16 colors, default)
                        <#>=1: compress to 2 bit color map (4 colors)
                        <#>=2: compress to 1 bit color map (2 colors)
  -mapoffset=<#>        the offset for the tile indexes in the tile map
                        can specify decimal using no prefix
                        can specify hexadecimal number using 0x prefix
  -mapwidth=<#>         specifies the map entry width in bytes (default is 1)
  -plane                specifies plane tile order and no tile reuse (default)
  -planewithmap         specifies plane tile order and tile reuse
  -sprite               specifies sprite tile order and no tile reuse
  -nocomments           do not print any comments in out
  -nolabels             do not print any labels in out
  -label=<name>         labels use <name> to make useful labels
                        example: Start<name>Tiles:
  -magicpink            treat #FF00FF as transparent
  -magicblack           treat #000000 as transparent
  -grey                 averages colors for using greyscale palette
  -dither=4x2           ordered dither using 4x2 matrix (only -grey for now)
  -dither=2x2           ordered dither using 2x2 matrix (only -grey for now)
  -dither=fs            dither using Floyd-Steinberg
  -dither=r             dither using Riemersma
  -v=<#>                specify verbosity

''')
    raise SystemExit(1)


def read_palette():
    global palette_file, palette_count, colors, palette_offset, tmp_file, tmp_file_remove_after_use, missing_colors

    if palette_file == '':
        return

    if not os.path.exists(palette_file):
        raise SystemExit(f"Bad palette file: {palette_file}\n")

    tmp_file_remove = False
    if re.search(r'\.(asm|68k)$', palette_file, re.I):
        palette_asm_file = palette_file
        palette_file = tmp_file
        tmp_file_remove = tmp_file_remove_after_use
        subprocess.call(['scdasm', f'-v={verbosity}', palette_asm_file, palette_file])
        if not os.path.exists(palette_file):
            raise SystemExit(f"Bad scdasm since didn't make: {palette_file}\n")

    if palette_count <= 0:
        file_size = os.path.getsize(palette_file)
        palette_count = (file_size - palette_offset) >> 5

    palette_count_in_bytes = palette_count * 32

    with open(palette_file, 'rb') as f:
        f.seek(palette_offset, 0)
        palette_data_buffer = f.read(palette_count_in_bytes)

    for palette_data_byte in range(0, len(palette_data_buffer), 2):
        if (palette_data_byte % 32) > 0:
            colors.append(palette_data_buffer[palette_data_byte:palette_data_byte + 2])

    if tmp_file_remove:
        try:
            os.unlink(tmp_file)
        except OSError:
            pass


def read_tiles():
    global tiles_file, tiles_count, tiles, tiles_offset, tiles_width_shift, tiles_width, tmp_file, tmp_file_remove_after_use

    if tiles_file == '':
        return

    if not os.path.exists(tiles_file):
        raise SystemExit(f"Bad tiles file: {tiles_file}\n")

    tmp_file_remove = False
    if re.search(r'\.(asm|68k)$', tiles_file, re.I):
        tiles_asm_file = tiles_file
        tiles_file = tmp_file
        tmp_file_remove = tmp_file_remove_after_use
        subprocess.call(['scdasm', f'-v={verbosity}', tiles_asm_file, tiles_file])
        if not os.path.exists(tiles_file):
            raise SystemExit(f"Bad scdasm since didn't make: {tiles_file}\n")

    if tiles_count <= 0:
        file_size = os.path.getsize(tiles_file)
        tiles_count = (file_size - tiles_offset) >> tiles_width_shift

    tiles_count_in_bytes = tiles_count * tiles_width

    with open(tiles_file, 'rb') as f:
        f.seek(tiles_offset, 0)
        tiles_data_buffer = f.read(tiles_count_in_bytes)

    for tiles_index in range(tiles_count):
        if tiles_compress == 0:
            tile_data = tiles_data_buffer[tiles_index * tiles_width:(tiles_index + 1) * tiles_width]
        else:
            raise SystemExit("Cannot handle unextracting compressed tiles yet\n")
        tiles.append(tile_data)

    if tmp_file_remove:
        try:
            os.unlink(tmp_file)
        except OSError:
            pass


def encode_video_frame(img):
    """Pack a remapped frame into plane-order 4-bit tiles and one VDP palette."""
    from scdimgvdppalette import convert_vdp_color_int_to_vdp_color, vdp_color_indices

    pixels = numpy.array(img)
    colors = vdp_color_indices(pixels)
    transparent = 512
    if img.alpha_channel and pixels.ndim == 3 and pixels.shape[2] >= 4:
        colors[pixels[:, :, 3] < 13] = transparent

    height, width = colors.shape
    tile_colors = colors.reshape(height // 8, 8, width // 8, 8).transpose(0, 2, 1, 3).ravel()

    # Palette indices follow first use in tile order, including for solid black.
    values, first = numpy.unique(tile_colors, return_index=True)
    values = values[numpy.argsort(first)]
    values = values[values != transparent]
    if len(values) > 15:
        sys.stderr.write("Colors detected exceeded colors allowed in palette\n")
        values = values[:15]

    lookup = numpy.zeros(513, dtype=numpy.uint8)
    lookup[values] = numpy.arange(1, len(values) + 1, dtype=numpy.uint8)
    indices = lookup[tile_colors]
    tiles = (indices[::2] << 4) | indices[1::2]

    palette = b''
    if len(values):
        palette = (b'\0\0' + b''.join(
            convert_vdp_color_int_to_vdp_color(int(color)) for color in values
        )).ljust(32, b'\0')
    return tiles.tobytes(), palette


def img2tile(img_file):
    global img, img_alpha, tiles_order_plane, tilemap_rows, tiles_order_mattered, dither_fs, dither_r, colors, cache_get_palette_index

    img = Image(filename=img_file)
    img_alpha = img.alpha_channel
    width = img.width
    height = img.height

    # Dithering setup
    if dither_fs or dither_r:
        colors_length = len(colors)
        palette_arr = numpy.zeros((1, colors_length, 3), dtype=numpy.uint8)

        for colors_index in range(colors_length):
            c = colors[colors_index]
            r = ((c[0] & 0x0E) / 14.0) * 0.95 + 0.025
            g = (((c[1] >> 4) & 0x0E) / 14.0) * 0.95 + 0.025
            b = ((c[1] & 0x0E) / 14.0) * 0.95 + 0.025

            palette_arr[0, colors_index, 0] = int(round(r * 255.0))
            palette_arr[0, colors_index, 1] = int(round(g * 255.0))
            palette_arr[0, colors_index, 2] = int(round(b * 255.0))

        img_palette = Image.from_array(palette_arr)

        if dither_fs:
            img.remap(affinity=img_palette, dither='Floyd-Steinberg')
        elif dither_r:
            img.remap(affinity=img_palette, dither='Riemersma')

    # Convert image to numpy array for pixel access
    img_array = numpy.array(img)
    if img_array.ndim == 2:
        img_array = numpy.stack([img_array, img_array, img_array], axis=-1)

    w = int(width / 8)
    h = int(height / 8)

    if w > 1 or h > 1:
        tiles_order_mattered = True

    if tiles_order_plane:
        # plane order
        for y in range(0, height, 8):
            tilemap_row = b''
            for x in range(0, width, 8):
                tile_index = read_img_tile(x, y, img_array)
                if tilemap_width == 1:
                    tilemap_row += bytes([tile_index & 0xFF])
                elif tilemap_width == 2:
                    tilemap_row += struct.pack('>H', tile_index)
            tilemap_rows.append(tilemap_row)
    else:
        # sprite order
        for x in range(0, width, 8):
            for y in range(0, height, 8):
                read_img_tile(x, y, img_array)


def read_img_tile(x, y, img_array):
    global tiles, tilemap_offset, tiles_reuse, missing_tiles, colors

    tile = b''
    for subrow in range(8):
        y2 = y + subrow
        for i in range(4):
            x2 = x + 2 * i
            value_hi = get_palette_index(x2, y2, img_array)
            value_lo = get_palette_index(x2 + 1, y2, img_array)
            tile += bytes([(value_hi << 4) | value_lo])

    tile_used = -1
    if tiles_reuse:
        for tile_index in range(len(tiles)):
            if tiles[tile_index] == tile:
                tile_used = tile_index + tilemap_offset
                break
        if tile_used < 0:
            missing_tiles += 1

    if tile_used < 0:
        tiles.append(tile)
        tile_used = len(tiles) - 1 + tilemap_offset

    return tile_used


def get_palette_index(x, y, img_array):
    global img_alpha, dither_4x2, dither_2x2, grey, magic_pink, magic_black, colors, cache_get_palette_index, missing_colors, palette_count

    # Get pixel values
    height, width = img_array.shape[:2]
    channels = img_array.shape[2] if img_array.ndim == 3 else 1

    # Bounds check
    if x < 0 or x >= width or y < 0 or y >= height:
        return 0

    # If fully transparent, shortcut with transparent index
    if img_alpha and channels >= 4:
        alpha = float(img_array[y, x, 3]) / 255.0
        if alpha < 0.05:
            return 0

    # Get RGB value
    if channels >= 3:
        r = float(img_array[y, x, 0]) / 255.0
        g = float(img_array[y, x, 1]) / 255.0
        b = float(img_array[y, x, 2]) / 255.0
    else:
        r = g = b = float(img_array[y, x, 0]) / 255.0

    ordered_dither_add = 0
    if dither_4x2:
        ordered_dither_add = ORDER_DITHER_4X2[(4 * (y & 1) + (x & 3))] << 2
    elif dither_2x2:
        ordered_dither_add = ORDER_DITHER_2X2[(2 * (y & 1) + (x & 1))] << 3

    if grey:
        avg = (int(85 * (r + g + b) + ordered_dither_add)) >> 5
        if avg > 7:
            avg = 7
        color = bytes([avg << 1, (avg << 5) | (avg << 1)])
    else:
        b_val = (int(255 * b) >> 5) << 1
        g_val = int(255 * g) >> 5
        r_val = int(255 * r) >> 5
        color = bytes([
            b_val,
            (g_val << 5) | (r_val << 1)
        ])

    index = -1

    if color in cache_get_palette_index:
        index = cache_get_palette_index[color]
        return index
    elif (magic_pink and color == bytes([0x0E, 0x0E])) or (magic_black and color == bytes([0x00, 0x00])):
        index = 0
    else:
        # Find color in palette
        for colors_index in range(len(colors)):
            if color == colors[colors_index]:
                index = colors_index + int(colors_index / 15) + 1
                break

    if index < 0 and len(colors) < palette_count * 15:
        colors.append(color)
        index = len(colors) - 1 + int((len(colors) - 1) / 15) + 1

    if index < 0:
        missing_colors += 1
        index = 0

    cache_get_palette_index[color] = index

    return index


def write_output_all():
    global output_all_order, output_all_file

    if output_all_order == '' or output_all_file == '':
        return

    file_contents = ''
    for i in range(len(output_all_order)):
        output_type = output_all_order[i]
        if output_type == 'p':
            file_contents += get_output_palette_data(False)
        elif output_type == 't':
            file_contents += get_output_tiles_data(False)
        elif output_type == 'm':
            file_contents += get_output_tilemap_data(False)
        else:
            raise SystemExit(f"Unsupported asm order character: {output_type}\n")

    with open(output_all_file, 'w') as f:
        f.write(file_contents)


def write_output_palette():
    global output_palette, output_palette_bin

    if output_palette == '':
        return

    file_contents = get_output_palette_data(output_palette_bin)
    mode = 'wb' if output_palette_bin else 'w'
    with open(output_palette, mode) as f:
        f.write(file_contents)


def get_output_palette_data(binary):
    global palette_count, colors, comments, labels, label

    if len(colors) == 0:
        return b'' if binary else ''

    file_contents = '' if not binary else b''

    if not binary:
        if comments:
            file_contents += ";; palette\n"
        if labels:
            file_contents += f"Start{label}Palette:\n"

    for palette_index in range(palette_count):
        if binary:
            file_contents += struct.pack('>H', 0x0000)
        else:
            file_contents += " dc.w $0000\n"

        for i in range(15):
            colors_index = palette_index * 15 + i
            if colors_index < len(colors):
                if binary:
                    file_contents += colors[colors_index]
                else:
                    word = struct.unpack('>H', colors[colors_index])[0]
                    file_contents += f" dc.w ${word:04X}\n"
            else:
                if binary:
                    file_contents += struct.pack('>H', 0x0000)
                else:
                    file_contents += " dc.w $0000\n"

    if not binary and labels:
        file_contents += f"End{label}Palette:\n"

    return file_contents


def write_output_tiles():
    global output_tiles, output_tiles_bin

    if output_tiles == '':
        return

    file_contents = get_output_tiles_data(output_tiles_bin)
    mode = 'wb' if output_tiles_bin else 'w'
    with open(output_tiles, mode) as f:
        f.write(file_contents)


def get_output_tiles_data(binary):
    global tiles, tiles_order_mattered, tiles_order_plane, tiles_reuse, tiles_compress, comments, labels, label, tilemap_offset

    if len(tiles) == 0:
        return b'' if binary else ''

    file_contents = '' if not binary else b''

    if not binary:
        if comments:
            if not tiles_order_mattered:
                file_contents += " ;; tile data\n"
            elif not tiles_order_plane:
                file_contents += " ;; sprite order tile data\n"
            elif tiles_reuse:
                file_contents += " ;; plane order tile data with reuse\n"
            else:
                file_contents += " ;; plane order tile data with no reuse\n"
            if tiles_compress:
                file_contents += f" ;; compressed {tiles_compress}\n"
        if labels:
            file_contents += f"Start{label}Tiles:\n"

    for tile_index in range(len(tiles)):
        if not binary and comments:
            file_contents += f" ;; tile ${tile_index + tilemap_offset:02X}\n"

        if tiles_compress == 0:
            if binary:
                file_contents += tiles[tile_index]
            else:
                for i in range(0, len(tiles[tile_index]), 4):
                    value = struct.unpack('>I', tiles[tile_index][i:i+4])[0]
                    file_contents += f" dc.l ${value:08X}\n"
        elif tiles_compress == 1:
            for i in range(0, len(tiles[tile_index]), 4):
                v0 = struct.unpack('>H', tiles[tile_index][i:i+2])[0]
                v1 = struct.unpack('>H', tiles[tile_index][i+2:i+4])[0]
                value = v0 | (v1 << 2)
                if binary:
                    file_contents += struct.pack('>H', value)
                else:
                    file_contents += f" dc.w ${value:04X}\n"
        elif tiles_compress == 2:
            for i in range(0, len(tiles[tile_index]), 8):
                v0 = struct.unpack('>H', tiles[tile_index][i:i+2])[0]
                v1 = struct.unpack('>H', tiles[tile_index][i+2:i+4])[0]
                v2 = struct.unpack('>H', tiles[tile_index][i+4:i+6])[0]
                v3 = struct.unpack('>H', tiles[tile_index][i+6:i+8])[0]
                value = v0 | (v1 << 1) | (v2 << 2) | (v3 << 3)
                if binary:
                    file_contents += struct.pack('>H', value)
                else:
                    file_contents += f" dc.w ${value:04X}\n"
        else:
            raise SystemExit("Unsupported compress argument\n")

    if not binary and labels:
        file_contents += f"End{label}Tiles:\n"

    return file_contents


def write_output_tilemap():
    global output_tilemap, output_tilemap_bin

    if output_tilemap == '':
        return

    file_contents = get_output_tilemap_data(output_tilemap_bin)
    mode = 'wb' if output_tilemap_bin else 'w'
    with open(output_tilemap, mode) as f:
        f.write(file_contents)


def get_output_tilemap_data(binary):
    global tilemap_rows, tilemap_width, tilemap_offset, comments, labels, label, tiles_order_plane

    if len(tilemap_rows) == 0:
        return b'' if binary else ''

    file_contents = '' if not binary else b''

    if not binary:
        w = int(len(tilemap_rows[0]) / tilemap_width)
        h = len(tilemap_rows)
        if comments:
            if tiles_order_plane:
                file_contents += f" ;; plane order tile map ({w}x{h})\n"
            else:
                file_contents += f" ;; sprite order tile map ({w}x{h})\n"
        if labels:
            file_contents += f"{label}TileWidth: equ {w}\n"
            file_contents += f"{label}TileHeight: equ {h}\n"
            file_contents += f"Start{label}Map:\n"

    for y, tilemap_row in enumerate(tilemap_rows):
        if not binary:
            if tilemap_width == 1:
                file_contents += " dc.b "
            elif tilemap_width == 2:
                file_contents += " dc.w "
            else:
                raise SystemExit("Unsupported map width\n")

        for i in range(0, len(tilemap_row), tilemap_width):
            if binary:
                file_contents += tilemap_row[i:i+tilemap_width]
            else:
                if i:
                    file_contents += ','
                if tilemap_width == 1:
                    value = tilemap_row[i]
                    file_contents += f"${value:02X}"
                elif tilemap_width == 2:
                    value = struct.unpack('>H', tilemap_row[i:i+2])[0]
                    file_contents += f"${value:04X}"
                else:
                    raise SystemExit("Unsupported map width\n")

        if not binary:
            file_contents += "\n"
            if labels and y == 0:
                file_contents += f"StartRow{label}Map:\n"

    if not binary and labels:
        file_contents += f"End{label}Map:\n"

    return file_contents


###############################################################################
# Main
###############################################################################

def main(argv):
    global output_palette, output_palette_bin, output_tiles, output_tiles_bin, output_tilemap, output_tilemap_bin
    global output_all_order, output_all_file, palette_file, palette_offset, palette_count, tiles_file, tiles_offset
    global tiles_count, tiles_compress, tiles_width, tiles_width_shift, tiles_order_plane, tiles_reuse, tilemap_offset
    global tilemap_width, comments, labels, label, magic_pink, magic_black, grey, dither_4x2, dither_2x2, dither_fs, dither_r
    global verbosity, img_files, missing_colors

    if len(argv) < 1:
        help_and_exit()

    for arg in argv:
        m = re.match(r'^-asmpal(?:ette)?=(.*)$', arg, re.I)
        if m:
            output_palette = m.group(1)
            output_palette_bin = False
        elif re.match(r'^-asmtiles=(.*)$', arg, re.I):
            m = re.match(r'^-asmtiles=(.*)$', arg, re.I)
            output_tiles = m.group(1)
            output_tiles_bin = False
        elif re.match(r'^-asmmap=(.*)$', arg, re.I):
            m = re.match(r'^-asmmap=(.*)$', arg, re.I)
            output_tilemap = m.group(1)
            output_tilemap_bin = False
        elif re.match(r'^-binpal(?:ette)?=(.*)$', arg, re.I):
            m = re.match(r'^-binpal(?:ette)?=(.*)$', arg, re.I)
            output_palette = m.group(1)
            output_palette_bin = True
        elif re.match(r'^-bintiles=(.*)$', arg, re.I):
            m = re.match(r'^-bintiles=(.*)$', arg, re.I)
            output_tiles = m.group(1)
            output_tiles_bin = True
        elif re.match(r'^-binmap=(.*)$', arg, re.I):
            m = re.match(r'^-binmap=(.*)$', arg, re.I)
            output_tilemap = m.group(1)
            output_tilemap_bin = True
        elif re.match(r'^-asm=([mpt]+),(.*)$', arg, re.I):
            m = re.match(r'^-asm=([mpt]+),(.*)$', arg, re.I)
            output_all_order = m.group(1)
            output_all_file = m.group(2)
        elif re.match(r'^-pal(?:ette)?file=(.+)$', arg, re.I):
            m = re.match(r'^-pal(?:ette)?file=(.+)$', arg, re.I)
            palette_file = m.group(1)
        elif re.match(r'^-pal(?:ette)?byteoffset=(\d+)', arg, re.I):
            m = re.match(r'^-pal(?:ette)?byteoffset=(\d+)', arg, re.I)
            palette_offset = int(m.group(1))
        elif re.match(r'^-pal(?:ette)?offset=(\d+)$', arg, re.I):
            m = re.match(r'^-pal(?:ette)?offset=(\d+)$', arg, re.I)
            palette_offset = 32 * int(m.group(1))
        elif re.match(r'^-pal(?:ette)?count=(\d+)$', arg, re.I):
            m = re.match(r'^-pal(?:ette)?count=(\d+)$', arg, re.I)
            palette_count = int(m.group(1))
        elif re.match(r'^-tilesfile=(.+)$', arg, re.I):
            m = re.match(r'^-tilesfile=(.+)$', arg, re.I)
            tiles_file = m.group(1)
        elif re.match(r'^-tilesbyteoffset=(\d+)', arg, re.I):
            m = re.match(r'^-tilesbyteoffset=(\d+)', arg, re.I)
            tiles_offset = int(m.group(1))
        elif re.match(r'^-tilesoffset=(\d+)$', arg, re.I):
            m = re.match(r'^-tilesoffset=(\d+)$', arg, re.I)
            tiles_offset = 32 * int(m.group(1))
        elif re.match(r'^-tilescount=(\d+)$', arg, re.I):
            m = re.match(r'^-tilescount=(\d+)$', arg, re.I)
            tiles_count = int(m.group(1))
        elif re.match(r'^-compress=(\d+)$', arg, re.I):
            m = re.match(r'^-compress=(\d+)$', arg, re.I)
            tiles_compress = int(m.group(1))
        elif re.match(r'^-mapoffset=0x([0-9A-Fa-f]+)$', arg, re.I):
            m = re.match(r'^-mapoffset=0x([0-9A-Fa-f]+)$', arg, re.I)
            tilemap_offset = int(m.group(1), 16)
        elif re.match(r'^-mapoffset=(\d+)$', arg, re.I):
            m = re.match(r'^-mapoffset=(\d+)$', arg, re.I)
            tilemap_offset = int(m.group(1))
        elif re.match(r'^-mapwidth=([12])$', arg, re.I):
            m = re.match(r'^-mapwidth=([12])$', arg, re.I)
            tilemap_width = int(m.group(1))
        elif re.match(r'^-sprite$', arg, re.I):
            tiles_order_plane = False
            tiles_reuse = False
        elif re.match(r'^-plane$', arg, re.I):
            tiles_order_plane = True
            tiles_reuse = False
        elif re.match(r'^-planewithmap$', arg, re.I):
            tiles_order_plane = True
            tiles_reuse = True
        elif re.match(r'^-nocomments$', arg, re.I):
            comments = False
        elif re.match(r'^-nolabels$', arg, re.I):
            labels = False
        elif re.match(r'^-label=(.+)$', arg, re.I):
            m = re.match(r'^-label=(.+)$', arg, re.I)
            label = m.group(1)
        elif re.match(r'^-magicpink$', arg, re.I):
            magic_pink = True
        elif re.match(r'^-magicblack$', arg, re.I):
            magic_black = True
        elif re.match(r'^-gr[ae]y$', arg, re.I):
            grey = True
        elif re.match(r'^-dither=4x2$', arg, re.I):
            dither_4x2 = True
        elif re.match(r'^-dither=2x2$', arg, re.I):
            dither_2x2 = True
        elif re.match(r'^-dither=fs$', arg, re.I):
            dither_fs = True
        elif re.match(r'^-dither=r$', arg, re.I):
            dither_r = True
        elif re.match(r'^-v=(\d+)$', arg, re.I):
            m = re.match(r'^-v=(\d+)$', arg, re.I)
            verbosity = int(m.group(1))
        elif os.path.exists(arg):
            img_files.append(arg)
        else:
            sys.stderr.write(f"\nCould not parse argument: {arg}\n")
            help_and_exit()

    if len(img_files) < 1:
        sys.stderr.write("\nNeed to specify image files\n")
        help_and_exit()

    if tiles_compress == 1:
        tiles_width = 16
        tiles_width_shift = 4
    elif tiles_compress == 2:
        tiles_width = 8
        tiles_width_shift = 3
    elif tiles_compress != 0:
        raise SystemExit("Unsupported compress argument\n")

    if label == '' and len(img_files) == 1:
        label = img_files[0]
        label = re.sub(r'\..+$', '', label)
        label = re.sub(r'[^A-Za-z0-9]', '', label)

    read_palette()
    read_tiles()

    for img_file in img_files:
        img2tile(img_file)

    if missing_colors:
        sys.stderr.write("Colors detected exceeded colors allowed in palette\n")

    if output_all_order != '':
        write_output_all()
    else:
        write_output_palette()
        write_output_tiles()
        write_output_tilemap()


if __name__ == '__main__':
    main(sys.argv[1:])
