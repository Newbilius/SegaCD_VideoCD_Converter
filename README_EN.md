# SegaCD Cinepack Video CD Converter

This script takes a video in any format supported by FFMPEG, converts it to the Cinepak format for Sega CD / Mega-CD, and then builds a CUE+BIN disc image containing the converted video and a player application. When inserted into a console, the player starts automatically. No playback controls (rewind, pause, etc.) are currently implemented. When playback reaches the end of the video, it freezes on the last frame.

## Limitations

Only 4:3 aspect ratio is supported. Maximum video length is 3 minutes and 40 seconds. In theory, the player should be able to play longer videos, but for some reason it consistently freezes at this point.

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

The `--fps`, `--region`, and `--dithering` options match the Linux script.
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
- perlmagick
- ffmpeg
- parallel
- bc

Example installation on Ubuntu:
```bash
apt install perl python3 python3-numpy python3-wand imagemagick perlmagick ffmpeg parallel bc
```

#### ASMX Compiler

The disc image build process requires the ASMX assembler: [ASMX](https://github.com/db-electronics/asmx). Build it using "make" command and put "asmx" binary to /usr/local/bin

## Запуск

Place your video file in the "converter" directory and run the script, replacing "video.mp4" with the name of your file:

```bash
./convert.sh --file video.mp4
```

Run the script without parameters to see the current command-line options:

```bash
./convert.sh
```

Currently available options:
1) ```--fps <number>``` - Frames per second. Default: 8. At 10+ frames the video may start to stutter periodically.
2) ```--region <value>``` - Target console region. Supported values: "U" (USA), "E" (Europe), "J" ("Japan"), "all" (separate images for all supported regions)


3) ```--dithering <value>``` - dithering mode. Default: 2x2.
- none - no dithering
- r - Riemersma dithering
- fs - Floyd-Steinberg dithering
- 2x2 - ordered 2x2
- 4x2 - ordered 4x2
- 4x4 - ordered 4x4

Example:
```bash
./convert.sh --file video.mp4 --fps 15 --region all --dithering fs
```

## References

- [scdtools](https://github.com/classiccoding/scdtools)
- [Demystifying Cinepak For Sega
](https://forums.sonicretro.org/threads/demystifying-cinepak-for-sega.26243/)
- [Various sources from across the internet](sources_of_information)
