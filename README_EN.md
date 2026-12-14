# Sega CD Cinepak Video CD Converter

The converter takes video in any format FFmpeg supports and builds an ISO + CUE disc image for Sega CD / Mega-CD. The disc contains the `VIDEO.CIN` movie and a Cinepak player that starts automatically when the disc boots.

## Installation

### Windows

Install 64-bit Python 3, FFmpeg with `ffprobe.exe`, Strawberry Perl, the DLL build of ImageMagick, and a Windows build of ASMX. Install the Python packages with `python -m pip install numpy Wand`. Add Python, FFmpeg, Perl, and ASMX to `PATH`. If Wand cannot locate ImageMagick, set `MAGICK_HOME` to the directory containing its DLLs.

For a project-local setup, use `.windows-tools\venv` for Python with `numpy` and `Wand` installed, `.windows-tools\strawberry` for Strawberry Perl, `.windows-tools\imagemagick` for ImageMagick, and `.windows-tools\bin` for `asmx.exe`. The scripts prefer these tools when present. FFmpeg and ffprobe must be available on `PATH`.

### Linux

Install the dependencies. On Ubuntu, for example:

```bash
sudo apt install perl python3 python3-numpy python3-wand imagemagick ffmpeg
```

Build ASMX with `make` and put the `asmx` binary in a directory on `PATH`, such as `/usr/local/bin`. [ASMX source code](https://github.com/db-electronics/asmx)

## Usage

From the project root in PowerShell:

```powershell
.\converter\convert.ps1 --file "C:\Videos\my clip.mp4" --output-dir ".\results"
```

On Linux, from the project root:

```bash
sh ./converter/convert.sh --file "/path/to/my clip.mp4" --output-dir ./results
```

Both wrappers run `converter/convert.py` and accept the same options. Pass `--help` to see the command-line help. Relative input and output paths are resolved from the current directory.

Without `--output-dir`, the PowerShell wrapper and direct invocation of `convert.py` write to the current directory. The shell wrapper writes to `converter/make_cd`. Existing files with matching names are protected from overwrites.

For a single region, the output is `VIDEO.ISO` and `VIDEO.CUE`. With `--region all`, the converter creates one pair per region, named `VIDEO_US`, `VIDEO_JP`, and `VIDEO_EU`.

### Options

| Option | Description |
| --- | --- |
| `--file PATH` | Required path to the input video. |
| `--output-dir DIRECTORY` | Destination for the ISO and CUE files. |
| `--region U\|J\|E\|all` | USA (`U`, default), Japan (`J`), Europe (`E`), or all three (`all`). |
| `--fps NUMBER` | Frame rate, 8 fps by default. Fractional values such as `8.5` are supported. |
| `--size WIDTHxHEIGHT` | Output frame size, `256x192` by default. Both dimensions must be multiples of 8 and at least 8 pixels. The maximum is 256×192. |
| `--palettes 1\|2` | One palette by default, with up to 15 colors per frame. Two palettes allow up to 30 colors per frame. Each 8×8 tile uses one palette and up to 15 colors. |
| `--dithering MODE` | `none` disables dithering, `r` selects Riemersma, and `fs` selects Floyd–Steinberg. `2x2`, `4x2`, and `4x4` select ordered dithering. |
| `--playback smooth\|legacy` | Scaling and encoding profile. Defaults to `smooth`. |

### Playback profiles

- **`smooth`** fits the video inside the output frame, preserving its aspect ratio and adding black bars where needed. It targets 120 kB/s including audio and a packed frame limit of 16 KiB. The converter stabilizes palette indices. For frames over budget, it can reuse similar tiles from two frames earlier or replace individual blocks with close matches from the codebook.
- **`legacy`** scales the image to the requested dimensions, stretching it as needed, and encodes without the CD read budget optimizations. It uses `2x2` dithering by default.

If you omit `--dithering` in `smooth`, the converter starts with `2x2`. If a frame still exceeds the budget after optimization, it re-encodes the entire movie with `none`. An explicit dither mode applies to the whole movie. If the final stream exceeds the budget, the converter warns that playback may stutter and builds the image at the requested frame size and rate.

## Playback

Open the CUE for your region in an emulator and keep the matching ISO alongside it. Audio is encoded as 8-bit mono PCM at 16,276 Hz. Videos without an audio track are supported.

On the first controller, press **A**, **B**, **C**, or **Start** to pause video and audio. Press any of those buttons again to resume from the same point. The player holds the last frame when the video ends.

## References

- [scdtools](https://github.com/classiccoding/scdtools)
- [Demystifying Cinepak For Sega](https://forums.sonicretro.org/threads/demystifying-cinepak-for-sega.26243/)
- [Background material on the format and player](sources_of_information/)
