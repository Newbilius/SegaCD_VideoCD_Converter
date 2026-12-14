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
# convert images to VDP friendly images for megadrive/megacd development
#
# Python port of the Perl "scdimgvdppalette" tool.  It uses Wand (a Python
# binding for ImageMagick) in place of Perl's Image::Magick, and inlines the
# subset of SCDTools::Palette that this tool actually needs.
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
# VDP color conversion helpers (ports of the SCDTools::Palette Convert* subs)
###############################################################################

# Map an 8-bit channel value (0..255) to the VDP's 3-bit level (0..7).
#
# The Perl code computes int(255*normalized) >> 5, where normalized is the
# ImageMagick-normalized channel value.  For an 8-bit-derived value v that is
# int(255*(v/255.0)) >> 5.  The float round-trip (v/255.0)*255 is NOT always
# exactly v (e.g. 32 -> 31.9999... -> 31), so a naive v>>5 would disagree with
# the Perl tool at exact multiples of 32.  We reproduce the Perl math exactly
# via a lookup table so output matches the original.
_VDP3_LUT = numpy.array(
    [int(255.0 * (v / 255.0)) >> 5 for v in range(256)],
    dtype=numpy.int16,
)


def vdp_color_indices(arr):
    if arr.ndim == 2 or arr.shape[2] < 3:
        grey = _VDP3_LUT[arr if arr.ndim == 2 else arr[:, :, 0]]
        return (grey << 6) | (grey << 3) | grey
    r, g, b = _VDP3_LUT[arr[:, :, :3]].transpose(2, 0, 1)
    return (b << 6) | (g << 3) | r


def convert_rgb_normalized_to_vdp_color_int(r, g, b):
    # r, g, b are normalized (0..1)
    r3 = int(255.0 * r) >> 5
    g3 = int(255.0 * g) >> 5
    b3 = int(255.0 * b) >> 5
    return (b3 << 6) | (g3 << 3) | r3


def convert_vdp_color_int_to_vdp_color(color_int):
    byte0 = 0x0E & (color_int >> 5)
    byte1 = (0xE0 & (color_int << 2)) | (0x0E & (color_int << 1))
    return bytes([byte0, byte1])


def convert_vdp_color_to_rgb_normalized(color):
    byte0 = color[0]
    byte1 = color[1]
    r = (byte1 & 0xE) / 15.0
    g = ((byte1 >> 4) & 0xE) / 15.0
    b = (byte0 & 0xE) / 15.0
    return (r, g, b)


###############################################################################
# Ordered dither matrices (ports of the SCDTools::Palette order dither tables)
###############################################################################

_ORDER_DITHER_2X2 = [0, 3, 2, 1]
_ORDER_DITHER_4X2 = [0, 6, 1, 7, 4, 2, 5, 3]
_ORDER_DITHER_2X4 = [0, 6, 4, 2, 1, 7, 5, 3]
_ORDER_DITHER_4X4 = [0, 12, 3, 15, 8, 4, 11, 7, 2, 14, 1, 13, 10, 6, 9, 5]
_ORDER_DITHER_8X8 = [
    0, 48, 12, 60, 3, 51, 15, 63, 32, 16, 44, 28, 35, 19, 47, 31,
    8, 56, 4, 52, 11, 59, 7, 55, 40, 24, 36, 20, 43, 27, 39, 23,
    2, 50, 14, 62, 1, 49, 13, 61, 34, 18, 46, 30, 33, 17, 45, 29,
    10, 58, 6, 54, 9, 57, 5, 53, 42, 26, 38, 22, 41, 25, 37, 21,
]


def ordered_dither_tile(fmt):
    # Returns the (rows x cols) tile of dither add values, already scaled by the
    # same shift the Perl GetOrderedDitherAdd applies.  Layout matches the
    # index math there: index = cols*(y & (rows-1)) + (x & (cols-1)).
    if fmt == '8x8':
        return (numpy.array(_ORDER_DITHER_8X8).reshape(8, 8) << 2)
    if fmt == '4x4':
        return (numpy.array(_ORDER_DITHER_4X4).reshape(4, 4) << 4)
    if fmt == '4x2':
        return (numpy.array(_ORDER_DITHER_4X2).reshape(2, 4) << 5)
    if fmt == '2x4':
        return (numpy.array(_ORDER_DITHER_2X4).reshape(4, 2) << 5)
    if fmt == '2x2':
        return (numpy.array(_ORDER_DITHER_2X2).reshape(2, 2) << 6)
    return None


def apply_ordered_dither(arr, mode):
    tile = ordered_dither_tile(mode)
    height, width = arr.shape[:2]
    th, tw = tile.shape
    ys = numpy.arange(height) % th
    xs = numpy.arange(width) % tw
    field = tile[numpy.ix_(ys, xs)].astype(numpy.float64) / 2048.0
    rgb = arr.astype(numpy.float64) / 255.0
    rgb += field[:, :, None]
    numpy.clip(rgb, 0.0, 1.0, out=rgb)
    return numpy.clip(numpy.round(rgb * 255.0), 0, 255).astype(numpy.uint8)


###############################################################################
# VdpPalette: inlined subset of SCDTools::Palette used by this tool
###############################################################################

_CONSTANT_COLOR_BLACK = bytes([0x00, 0x00])
_CONSTANT_COLOR_PINK = bytes([0x0E, 0x0E])

_TMP_FILE = 'TMP.BIN'
_TMP_FILE_REMOVE_AFTER_USE = True


def get_help_string():
    return '''[options-palette]
  -asmpal=<file>        output palette to assembly file
  -binpal=<file>        output palette to binary file
  -palfile=<file>       specifies the palette
  -paloffset=<#>        palette offset of the first palette in the palette file
  -palbyteoffset=<#>    byte offset of the first palette in the palette file
  -palcount=<#>         specifies the number of palettes in use
  -magicpink            treat #FF00FF as transparent
  -magicblack           treat #000000 as transparent
  -colorzeronormal      treat color zero of each palette as a normal pixel
  -directcolor          treat palette as 512 colors
  -addcolor=BGR         add VDP hex color to palette
'''


class VdpPalette:
    def __init__(self):
        self.colors = []
        self.colors_count = 0
        self.colors_count_read = 0
        self.colors_missing = {}
        self.entries_per_palette = 16
        self.colors_per_palette = 15
        self.palette_count = 1
        self.file_output_asm = ''
        self.file_output_bin = ''
        self.file_input = ''
        self.file_input_offset = 0
        self.magic_pink = 0
        self.magic_black = 0
        self.verbosity = 2
        self.comments = 1
        self.labels = 1
        self.label = ''

    def reset(self):
        self.set_max_color_count(self.colors_count_read)

    def set_max_color_count(self, count):
        count = int(count)
        if self.colors_count > count:
            del self.colors[count:]
            self.colors_count = count
            if count < self.colors_count_read:
                self.colors_count_read = count

    def get_colors_count_read(self):
        return self.colors_count_read

    def get_colors_count(self):
        return self.colors_count

    def get_entries_per_palette(self):
        return self.entries_per_palette

    def get_colors_per_palette(self):
        return self.colors_per_palette

    def get_palette_count(self):
        return self.palette_count

    def set_palette_count(self, arg):
        self.palette_count = arg

    def parse_arg(self, arg):
        m = re.match(r'^-pal(?:ette)?count=(\d+)$', arg, re.I)
        if m:
            self.palette_count = int(m.group(1))
            return True
        m = re.match(r'^-asmpal(?:ette)?=(.*)$', arg, re.I)
        if m:
            self.file_output_asm = m.group(1)
            return True
        m = re.match(r'^-binpal(?:ette)?=(.*)$', arg, re.I)
        if m:
            self.file_output_bin = m.group(1)
            return True
        m = re.match(r'^-pal(?:ette)?file=(.+)$', arg, re.I)
        if m:
            self.file_input = m.group(1)
            return True
        m = re.match(r'^-pal(?:ette)?byteoffset=0x([0-9A-F]+)', arg, re.I)
        if m:
            self.file_input_offset = int(m.group(1), 16)
            return True
        m = re.match(r'^-pal(?:ette)?byteoffset=(\d+)', arg, re.I)
        if m:
            self.file_input_offset = int(m.group(1))
            return True
        m = re.match(r'^-pal(?:ette)?offset=(0x[0-9A-F]+)$', arg, re.I)
        if m:
            self.file_input_offset = 32 * int(m.group(1), 16)
            return True
        m = re.match(r'^-pal(?:ette)?offset=(\d+)$', arg, re.I)
        if m:
            self.file_input_offset = 32 * int(m.group(1))
            return True
        if re.match(r'^-magicpink$', arg, re.I):
            self.magic_pink = 1
            return True
        if re.match(r'^-magicblack$', arg, re.I):
            self.magic_black = 1
            return True
        if re.match(r'^-colorzeronormal$', arg, re.I):
            self.colors_per_palette = 16
            self.entries_per_palette = 16
            return True
        if re.match(r'^-directcolor$', arg, re.I):
            self.colors_per_palette = 512
            self.entries_per_palette = 512
            return True
        m = re.match(r'^-addcolor=([02468ACE]{3})$', arg, re.I)
        if m:
            color_string = m.group(1)
            color = bytes([
                int(color_string[0], 16),
                (int(color_string[1], 16) << 4) | int(color_string[2], 16),
            ])
            self.add_color(color)
            self.colors_count_read = self.colors_count
            return True

        # NOTE: these options set state but return False, exactly as the Perl
        # SCDTools::Palette::ParseArg does.  Because this tool treats a
        # not-consumed argument as an error, passing them to scdimgvdppalette
        # will still trigger the usage/error path -- behavior preserved on
        # purpose for parity with the original.
        if re.match(r'^-nocomments$', arg, re.I):
            self.comments = 0
        elif re.match(r'^-nolabels$', arg, re.I):
            self.labels = 0
        else:
            m = re.match(r'^-label=(.+)$', arg, re.I)
            if m:
                self.label = m.group(1)
            else:
                m = re.match(r'^-v=(\d+)$', arg, re.I)
                if m:
                    self.verbosity = int(m.group(1))
        return False

    def read_palette(self):
        file_input = self.file_input
        if file_input == '':
            return
        if not os.path.exists(file_input):
            raise SystemExit("Bad palette file: " + file_input + "\n")
        tmp_file_remove = False
        if re.search(r'\.(asm|68k)$', file_input, re.I):
            asm_file = file_input
            file_input = _TMP_FILE
            tmp_file_remove = _TMP_FILE_REMOVE_AFTER_USE
            subprocess.call(
                ['scdasm', '-v=' + str(self.verbosity), asm_file, file_input]
            )
            if not os.path.exists(file_input):
                raise SystemExit("Bad scdasm since didn't make: " + file_input)

        if self.palette_count <= 0:
            # allow partial palette to count as a whole palette
            file_size = os.path.getsize(file_input)
            self.palette_count = int(
                (file_size - self.file_input_offset + 2 * self.entries_per_palette - 1)
                / (2 * self.entries_per_palette)
            )

        palette_count_in_bytes = 32 * int(self.palette_count)

        with open(file_input, 'rb') as data:
            data.seek(self.file_input_offset, 0)
            palette_data = data.read(palette_count_in_bytes)

        palette_read_count_in_bytes = len(palette_data)
        # for a partial palette, do not add empty colors (added on output)
        for palette_data_byte in range(0, palette_read_count_in_bytes, 2):
            # may add color zero of each palette depending on -colorzeronormal
            if ((palette_data_byte >> 1) & 0xF) >= (
                self.entries_per_palette - self.colors_per_palette
            ):
                self.add_color(palette_data[palette_data_byte:palette_data_byte + 2])

        if tmp_file_remove:
            try:
                os.unlink(_TMP_FILE)
            except OSError:
                pass

        self.colors_count_read = self.colors_count

    def output_palette(self):
        self.output_palette_for_file_and_bin_mode(self.file_output_asm, False)
        self.output_palette_for_file_and_bin_mode(self.file_output_bin, True)

    def output_palette_for_file_and_bin_mode(self, file, binary):
        if file == '':
            return
        file_contents = self.get_output_palette_data(binary)
        mode = 'wb' if binary else 'w'
        with open(file, mode) as data:
            data.write(file_contents)

    def get_output_palette_data(self, binary):
        if self.colors_count <= 0:
            return b'' if binary else ''
        if binary:
            file_contents = b''
        else:
            file_contents = ''
            if self.comments:
                file_contents += ";; palette\n"
            if self.labels:
                file_contents += "Start" + self.label + "Palette:\n"

        palette_index = 0
        while palette_index < self.palette_count:
            for _ in range(self.entries_per_palette - self.colors_per_palette):
                if binary:
                    file_contents += struct.pack('>H', 0x0000)
                else:
                    file_contents += " dc.w $0000\n"
            for i in range(self.colors_per_palette):
                colors_index = palette_index * self.colors_per_palette + i
                if colors_index < self.colors_count:
                    if binary:
                        file_contents += self.colors[colors_index]
                    else:
                        word = struct.unpack('>H', self.colors[colors_index])[0]
                        file_contents += " dc.w $%04X\n" % word
                else:
                    if binary:
                        file_contents += struct.pack('>H', 0x0000)
                    else:
                        file_contents += " dc.w $0000\n"
            palette_index += 1

        if not binary and self.labels:
            file_contents += "End" + self.label + "Palette:\n"
        return file_contents

    def get_color_index(self, color):
        if (self.magic_pink and color == _CONSTANT_COLOR_PINK) or (
            self.magic_black and color == _CONSTANT_COLOR_BLACK
        ):
            return 0
        index = self.get_color_index_with_no_adding(color)
        if index < 0:
            index = self.add_color(color)
        return index

    def get_color_index_with_no_adding(self, color):
        for colors_index in range(self.colors_count):
            if color == self.colors[colors_index]:
                # account for each palette having unused transparent index
                return (
                    (colors_index % self.colors_per_palette)
                    + self.entries_per_palette * (colors_index // self.colors_per_palette)
                    + (self.entries_per_palette - self.colors_per_palette)
                )
        return -1

    def set_color(self, index, color):
        self.colors[index] = color

    def add_color(self, color):
        if self.colors_count < self.colors_per_palette * self.palette_count:
            self.colors.append(color)
            colors_index = self.colors_count
            index = (
                (colors_index % self.colors_per_palette)
                + self.entries_per_palette * (colors_index // self.colors_per_palette)
                + (self.entries_per_palette - self.colors_per_palette)
            )
            self.colors_count += 1
            return index
        self.colors_missing[color] = self.colors_missing.get(color, 0) + 1
        return -1

    def add_colors_from_image(self, img):
        arr = numpy.array(img)
        indices = vdp_color_indices(arr)
        if img.alpha_channel and arr.ndim == 3 and arr.shape[2] >= 4:
            indices = indices[arr[:, :, 3] >= 13]
        counts = numpy.bincount(indices.ravel(), minlength=512)

        # add colors in order of most used to least used (tie-break lower int)
        order = numpy.argsort(-counts, kind='stable')
        known_colors = set(self.colors)
        for color_int_val in order:
            if counts[color_int_val] == 0:
                break
            color = convert_vdp_color_int_to_vdp_color(int(color_int_val))
            if color in known_colors:
                continue
            if (self.magic_pink and color == _CONSTANT_COLOR_PINK) or (
                self.magic_black and color == _CONSTANT_COLOR_BLACK
            ):
                continue
            # Each color occurs once in the histogram order.
            self.add_color(color)

    def update_palette_image(self):
        # Build a 1-row ImageMagick image whose pixels are the VDP palette
        # colors; used as the affinity/remap target.
        colors_count = self.colors_count
        arr = numpy.zeros((1, colors_count, 3), dtype=numpy.uint8)
        for colors_index in range(colors_count):
            r, g, b = convert_vdp_color_to_rgb_normalized(self.colors[colors_index])
            arr[0, colors_index, 0] = int(round(r * 255.0))
            arr[0, colors_index, 1] = int(round(g * 255.0))
            arr[0, colors_index, 2] = int(round(b * 255.0))
        return Image.from_array(arr)


###############################################################################
# Dither method mapping between this tool's short names and Wand/ImageMagick
###############################################################################

def _dither_method(name):
    if name == 'none':
        return 'no'
    if name == 'r':
        return 'riemersma'
    if name == 'fs':
        return 'floyd_steinberg'
    raise SystemExit("Bad dither: " + name + "\n")


def _remap(img, palette_image, dither_name):
    img.remap(affinity=palette_image, method=_dither_method(dither_name))


def _quantize(img, colors, treedepth, dither_name):
    method = _dither_method(dither_name)
    # Newer Wand accepts a dither-method string; older versions only accept a
    # bool.  Try the faithful string form first and fall back.
    try:
        img.quantize(
            number_colors=colors,
            treedepth=treedepth,
            dither=method,
            measure_error=True,
        )
    except (TypeError, ValueError):
        img.quantize(
            number_colors=colors,
            treedepth=treedepth,
            dither=(method != 'no'),
            measure_error=True,
        )


###############################################################################
# Main
###############################################################################

def help_and_exit(palette):
    sys.stderr.write('''
scdimgvdppalette [options] <imgfiles>

[description]
  Convert image to Sega VDP palette with dithering/quantization.
  It is suggested to avoid transparency since they can become partially
  transparent in the process and typically result in ugly edges.
  Still a work in progress.

''' + get_help_string() + '''[options]
  -maxcolors=<#>             specify max colors (default 15)
  -trim                      trims outside of image
  -resize=<x>x<y>            resize to a specific size
  -resizekeepaspect          keep aspect for -resize=
  -resizetotiles             resize the image to a tile boundary
                             (centered and uses black for pixel fill)
  -resizetoeventiles         resize the image to an even tile boundary
                             (centered and uses black for pixel fill)

[dither options]
  -dither=<dither>           set all dithering
  -dithervdp=<dither>        set dithering of palette to VDP colors
  -ditherquantize=<dither>   set dithering of palette quantization
  -ditherfinal=<dither>      set dithering of final image
  <dither>                   none - no dithering
                             r    - Riemersma dithering
                             fs   - Floyd-Steinberg dithering (default)
                             2x2  - ordered 2x2
                             4x2  - ordered 4x2
                             4x4  - ordered 4x4

''')
    raise SystemExit(1)


def center_extent(img, new_width, new_height):
    # Enlarge canvas to new_width x new_height with the original centered and
    # black used for the added border (matches the Perl Extent+Roll logic).
    old_width = img.width
    old_height = img.height
    if new_width == old_width and new_height == old_height:
        return
    x = -((new_width - old_width) >> 1)
    y = -((new_height - old_height) >> 1)
    img.background_color = Color('black')
    img.extent(width=new_width, height=new_height, x=x, y=y)


def img_extract_colors(img_file, palette, opts, verbose=True):
    resize_width = opts['resize_width']
    resize_height = opts['resize_height']
    resize_keep_aspect = opts['resize_keep_aspect']
    resize_to_tiles = opts['resize_to_tiles']
    trim = opts['trim']
    dither_ordered = opts['dither_ordered']
    dither_vdp = opts['dither_vdp']
    dither_quantize = opts['dither_quantize']
    dither_final = opts['dither_final']
    treedepth = opts['treedepth']
    debug = opts['debug']
    color_count_max = opts['color_count_max']

    img_original = Image(filename=img_file)

    if trim:
        img_original.trim()

    if resize_width and resize_height:
        width = img_original.width
        height = img_original.height
        width_new = resize_width
        height_new = resize_height
        if resize_keep_aspect:
            if width * resize_height > height * resize_width:
                height_new = int((height * resize_width / width) + 0.5)
            elif width * resize_height < height * resize_width:
                width_new = int((width * resize_height / height) + 0.5)
        img_original.resize(width_new, height_new, filter='cubic')
        if resize_width != width_new or resize_height != height_new:
            center_extent(img_original, resize_width, resize_height)

    if resize_to_tiles:
        width = img_original.width
        height = img_original.height
        boundary = resize_to_tiles * 8
        if width % boundary != 0 or height % boundary != 0:
            width_new = int((width + boundary - 1) / boundary) * boundary
            height_new = int((height + boundary - 1) / boundary) * boundary
            center_extent(img_original, width_new, height_new)

    if dither_ordered != '':
        arr = numpy.array(img_original)
        arr[:, :, :3] = apply_ordered_dither(arr[:, :, :3], dither_ordered)
        img_original = Image.from_array(arr)

    img = img_original.clone()

    if palette.get_colors_count_read() >= color_count_max:
        # palette read in already too big, make sure to remove extra colors
        palette.set_max_color_count(color_count_max)
    else:
        palette.reset()
        palette.add_colors_from_image(img)

    colors_length = palette.get_colors_count()

    if debug:
        img_palette = palette.update_palette_image()
        f = 'scdimgvdppalette_debugpal0_' + img_file
        print("Writing %s (VDP color palette for original image)" % f)
        img_palette.save(filename=f)

    if colors_length > color_count_max:
        if debug:
            _remap(img, img_palette, dither_vdp)
            f = 'scdimgvdppalette_debugimg0_' + img_file
            print("Writing %s (mapped to VDP colors, too many colors for single palette still)" % f)
            img.save(filename=f)
            img = img_original.clone()

        _quantize(img, color_count_max, treedepth, dither_quantize)

        if debug:
            f = 'scdimgvdppalette_debugimg1_' + img_file
            print("Writing %s (quantized to %d VDP colors)" % (f, color_count_max))
            img.save(filename=f)

        palette.reset()
        palette.add_colors_from_image(img)
        colors_length = palette.get_colors_count()

        # quantization got less than desired amount of colors
        # add in the most used ones that are missing
        if colors_length < color_count_max:
            # add in all the colors then trim to desired amount of colors
            palette.add_colors_from_image(img_original)
            palette.set_max_color_count(color_count_max)

        colors_length = palette.get_colors_count()

        if colors_length > color_count_max:
            sys.stderr.write("Quantization went beyond color count\n")
            palette.set_max_color_count(color_count_max)

        colors_length = palette.get_colors_count()

        if verbose:
            print("Quantization resulted in %d VDP colors" % colors_length)

        img_palette = palette.update_palette_image()

        if debug:
            f = 'scdimgvdppalette_debugpal1_' + img_file
            print("Writing %s (VDP color palette after quantization)" % f)
            img_palette.save(filename=f)
        palette.output_palette()

        img = img_original.clone()
    else:
        img_palette = palette.update_palette_image()
        if verbose and palette.get_colors_count_read() != colors_length:
            print("Image only has %d VDP colors" % colors_length)

    if verbose:
        print(dither_final)
    _remap(img, img_palette, dither_final)

    # restore original alpha
    img.composite(img_original, operator='dst_in')
    return img


def palette_options():
    return {
        'resize_width': 0,
        'resize_height': 0,
        'resize_keep_aspect': 0,
        'resize_to_tiles': 0,
        'trim': 0,
        'dither_ordered': '',
        'dither_vdp': 'fs',
        'dither_quantize': 'fs',
        'dither_final': 'fs',
        # recommended to be log2(colors); going bigger to 8 doesn't seem to
        # affect the final image but drastically lengthens the run time
        'treedepth': 4,
        'debug': 0,
        'color_count_max': 0,
    }


def set_dither(opts, mode):
    if mode in ('none', 'r', 'fs'):
        opts.update(dither_vdp=mode, dither_quantize=mode, dither_final=mode)
    else:
        opts.update(dither_ordered=mode, dither_vdp='none', dither_quantize='none', dither_final='none')


def main(argv):
    palette = VdpPalette()

    if len(argv) < 1:
        help_and_exit(palette)

    img_files = []
    opts = palette_options()

    for arg in argv:
        if palette.parse_arg(arg):
            pass
        elif re.match(r'^-resize=(\d+)x(\d+)$', arg, re.I):
            m = re.match(r'^-resize=(\d+)x(\d+)$', arg, re.I)
            opts['resize_width'] = int(m.group(1))
            opts['resize_height'] = int(m.group(2))
        elif re.match(r'^-resizeKeepAspect$', arg, re.I):
            opts['resize_keep_aspect'] = 1
        elif re.match(r'^-resizetotiles?$', arg, re.I):
            opts['resize_to_tiles'] = 1
        elif re.match(r'^-resizetoeventiles?$', arg, re.I):
            opts['resize_to_tiles'] = 2
        elif re.match(r'^-dither=(2x2|4x2|2x4|4x4|8x8)$', arg, re.I):
            m = re.match(r'^-dither=(2x2|4x2|2x4|4x4|8x8)$', arg, re.I)
            set_dither(opts, m.group(1))
        elif re.match(r'^-dither=(none|r|fs)$', arg, re.I):
            m = re.match(r'^-dither=(none|r|fs)$', arg, re.I)
            set_dither(opts, m.group(1).lower())
        elif re.match(r'^-dithervdp=(none|r|fs)$', arg, re.I):
            m = re.match(r'^-dithervdp=(none|r|fs)$', arg, re.I)
            opts['dither_vdp'] = m.group(1).lower()
        elif re.match(r'^-ditherquantize=(none|r|fs)$', arg, re.I):
            m = re.match(r'^-ditherquantize=(none|r|fs)$', arg, re.I)
            opts['dither_quantize'] = m.group(1).lower()
        elif re.match(r'^-ditherfinal=(none|r|fs)$', arg, re.I):
            m = re.match(r'^-ditherfinal=(none|r|fs)$', arg, re.I)
            opts['dither_final'] = m.group(1).lower()
        elif re.match(r'^-maxcolors=(\d+)$', arg, re.I):
            m = re.match(r'^-maxcolors=(\d+)$', arg, re.I)
            opts['color_count_max'] = int(m.group(1))
        elif re.match(r'^-trim$', arg, re.I):
            opts['trim'] = 1
        elif re.match(r'^-debug$', arg, re.I):
            opts['debug'] = 1
        elif os.path.exists(arg):
            img_files.append(arg)
        else:
            sys.stderr.write("\nCould not parse argument: %s\n" % arg)
            help_and_exit(palette)

    palette.read_palette()
    palette.set_palette_count(512 / 15)

    if opts['color_count_max'] <= 0:
        opts['color_count_max'] = palette.get_colors_per_palette()

    for img_file in img_files:
        filename = 'scdimgvdppalette_' + img_file
        with img_extract_colors(img_file, palette, opts) as img:
            if opts['debug']:
                print("Writing %s (original image dithered to quatized colors)" % filename)
            img.save(filename=filename)


if __name__ == '__main__':
    main(sys.argv[1:])
