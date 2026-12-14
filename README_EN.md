# SegaCD Cinepack Video CD Converter

This script takes a video in any format supported by FFMPEG, converts it to the Cinepak format for Sega CD / Mega-CD, and then builds a CUE+BIN disc image containing the converted video and a player application. When inserted into a console, the player starts automatically. Press **A**, **B**, **C**, or **Start** on the first controller to pause audio and video. Press any of those buttons again to resume from the same point. The player holds the last frame when the video ends.

## Limitations

Only 4:3 aspect ratio is supported.

The output video resolution is 256×192 with 15 colors per frame. Each frame can use its own palette, allowing the video to utilize the full color range available on the Sega Mega Drive / Sega Genesis. Sound - mono, 8 bit, sampling frequency 16276.

## Environment Setup

### Native Windows

From PowerShell in the project directory:

```powershell
.\converter\convert.ps1 --file "C:\Videos\my clip.mp4" --output-dir ".\results"
```

Install 64-bit Python 3 with `numpy` and `Wand` (`python -m pip install numpy Wand`),
FFmpeg with `ffprobe.exe`, Strawberry Perl, the DLL build of ImageMagick, and a
Windows build of `asmx.exe`. Add FFmpeg, Perl, and ASMX to `PATH`. If Wand cannot
locate ImageMagick, set `MAGICK_HOME` to the directory containing its DLLs.

The scripts also recognize a project-local Python environment at
`.windows-tools\venv`, Strawberry Perl at `.windows-tools\strawberry`,
ImageMagick at `.windows-tools\imagemagick`, and `asmx.exe` in
`.windows-tools\bin`. FFmpeg and ffprobe must be on `PATH`.

The conversion options are the same on Windows and Linux.
ISO and CUE files are written to the current directory unless you supply
`--output-dir`. Existing images with the same names are protected from overwrites.

### Linux

#### OS Repository Dependencies

To run the script, install the following packages:
- perl
- python3
- python3-numpy
- python3-wand 
- imagemagick
- ffmpeg

Example installation on Ubuntu:
```bash
apt install perl python3 python3-numpy python3-wand imagemagick ffmpeg
```

#### ASMX Compiler

The disc image build process requires the ASMX assembler: [ASMX](https://github.com/db-electronics/asmx). Build it using "make" command and put "asmx" binary to /usr/local/bin

## Запуск

Place your video file in the "converter" directory and run the script, replacing "video.mp4" with the name of your file:

```bash
sh ./convert.sh --file video.mp4
```

Use `--help` to see the current command-line options:

```bash
sh ./convert.sh --help
```

Currently available options:
1) ```--fps <number>``` - Frames per second. Default: 8. Try 10 fps for evenly spaced picture changes on PAL.
2) ```--region <value>``` - Target console region. Supported values: "U" (USA), "E" (Europe), "J" ("Japan"), "all" (separate images for all supported regions)


3) ```--dithering <value>``` - set the dither mode for the entire movie.
- none - no dithering
- r - Riemersma dithering
- fs - Floyd-Steinberg dithering
- 2x2 - ordered 2x2
- 4x2 - ordered 4x2
- 4x4 - ordered 4x4

### Playback optimization

Windows and Linux default to `--playback smooth`. It keeps the requested frame size and frame rate. Set the size with `--size 192x144`. The default is 256×192. The profile targets a sustained 120 kB/s including PCM, allows short bursts, and aims to keep each packed frame within 16 KiB.

- **For every frame**, the converter keeps palette indices stable where possible while preserving colors. This helps identical tiles match during encoding.
- **For frames over budget**, the encoder tries to reuse similar tiles from two frames earlier or replace individual blocks with close matches from the codebook. Later frames use the tiles actually stored.
- **If you omit `--dithering`**, the converter starts with `2x2`. If even one frame still exceeds the budget after those adjustments, the converter reprocesses the entire movie with `none`.
- **If you pass `--dithering 2x2`**, that mode applies to the entire movie. Palette stabilization, tile reuse, and block substitution still apply. The same rule holds for any explicit dither mode.

If the stream still exceeds the budget after compression adjustments, the converter builds the ISO and CUE at the requested size and frame rate and warns that playback may stutter. `--playback legacy` uses the original scaling and encoding.

Example:
```bash
sh ./convert.sh --file video.mp4 --size 192x144 --fps 12 --region all --dithering 2x2
```

## References

- [scdtools](https://github.com/classiccoding/scdtools)
- [Demystifying Cinepak For Sega
](https://forums.sonicretro.org/threads/demystifying-cinepak-for-sega.26243/)
- [Various sources from across the internet](sources_of_information)
