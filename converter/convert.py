#!/usr/bin/env python3
"""Build a Sega CD Cinepak disc image using native command-line tools."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from functools import partial
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from cinepak_stream import report_stream, stabilize_palettes


SOURCE = Path(__file__).resolve().parent
CD_FILES = (
    "SCDMAKE.CFG", "SP.ASM", "IP.ASM", "MAINPLAY.BIN", "SUBPLAY.BIN",
    "scdasm", "scdmake",
    "scdmake_us_prop.bin", "scdmake_us_pad.bin",
    "scdmake_jp_prop.bin", "scdmake_jp_pad.bin",
    "scdmake_eu_prop.bin", "scdmake_eu_pad.bin",
)


def frame_rate(value):
    try:
        rate = Decimal(value)
    except InvalidOperation as error:
        raise argparse.ArgumentTypeError("expected a positive decimal frame rate") from error
    if not rate.is_finite() or rate <= 0:
        raise argparse.ArgumentTypeError("expected a positive decimal frame rate")
    return rate


def frame_size(value):
    match = re.fullmatch(r"(\d+)x(\d+)", value)
    if match:
        width, height = map(int, match.groups())
        if 8 <= width <= 256 and 8 <= height <= 192 and not (width % 8 or height % 8):
            return width, height
    raise argparse.ArgumentTypeError("expected tile-aligned dimensions up to 256x192")


def tool_environment():
    env = os.environ.copy()
    if os.name != "nt":
        return env

    local = SOURCE.parent / ".windows-tools"
    magick = local / "imagemagick"
    if (magick / "magick.exe").is_file():
        env.setdefault("MAGICK_HOME", str(magick))
    paths = (
        local / "bin",
        local / "strawberry" / "perl" / "bin",
        local / "strawberry" / "c" / "bin",
        magick,
    )
    local_paths = [str(path) for path in paths if path.is_dir()]
    env["PATH"] = os.pathsep.join([*local_paths, env["PATH"]])
    # Native Windows Perl does not recognize the POSIX C.UTF-8 locale.
    env["LC_ALL"] = "C"
    return env


def publish_images(images, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    created = []
    try:
        for image in images:
            target = output_dir / image.name
            with image.open("rb") as source, target.open("xb") as destination:
                created.append(target)
                shutil.copyfileobj(source, destination)
    except (OSError, KeyboardInterrupt):
        for target in created:
            target.unlink()
        raise
    return created


def init_frame_worker(env):
    os.environ.update(env)
    # Parallelize across frames and avoid nested ImageMagick thread pools.
    os.environ.setdefault("MAGICK_THREAD_LIMIT", "1")


def prepare_frame(frame, dithering, palettes=1):
    if palettes == 2:
        from cinepak_palettes import encode_two_palette_frame

        tiles, colors, palette_map = encode_two_palette_frame(frame, dithering)
        frame.with_name(f"palmap{frame.name}.bin").write_bytes(palette_map)
    else:
        from scdimg2tile import encode_video_frame
        from scdimgvdppalette import VdpPalette, img_extract_colors, palette_options, set_dither

        palette = VdpPalette()
        palette.set_palette_count(512 / palette.get_colors_per_palette())
        opts = palette_options()
        opts["color_count_max"] = palette.get_colors_per_palette()
        set_dither(opts, dithering)
        with img_extract_colors(str(frame), palette, opts, verbose=False) as img:
            tiles, colors = encode_video_frame(img)
    frame.with_suffix(".png.bin").write_bytes(tiles)
    frame.with_name(f"paldata{frame.name}.bin").write_bytes(colors or bytes(32))


def encode_movie(args, work, cd, ffmpeg, perl, pcm_args, run, env):
    smooth = args.playback == "smooth"
    width, height = args.size or (256, 192)
    dithers = [args.dithering or "2x2"]
    if smooth and args.dithering is None:
        dithers.append("none")

    # Match the original bc expression's truncation after each division.
    precision = Decimal("0.00001")
    ticks = (600 / args.fps).quantize(precision, rounding=ROUND_DOWN)
    duration = (ticks * 16276 / 16000).quantize(precision, rounding=ROUND_DOWN)
    if duration < 1:
        raise ValueError("Frame rate exceeds the resolution of the player timer")

    cpu_count = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    attempt = work / "frames"
    attempt.mkdir()
    if smooth:
        # Fit display aspect ratio, including anamorphic sources, in the tile grid.
        filter_chain = (
            f"scale=w='max(2,trunc(min({width},{height}*dar)/2)*2)'"
            f":h='max(2,trunc(min({height},{width}/dar)/2)*2)',"
            f"setsar=1,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
        )
        scale = ("-vf", filter_chain)
    else:
        scale = ("-s", f"{width}x{height}")
    print(f"Extracting {width}x{height} video", flush=True)
    run(*ffmpeg, "-an", *scale, "-r", f"{args.fps:f}", "image%09d.png", cwd=attempt)
    frames = sorted(attempt.glob("image*.png"))
    if not frames:
        raise ValueError("FFmpeg produced no video frames")

    mux = (
        perl, work / "scdcinepakencode", f"-frameduration={duration:f}",
        f"-width={width}", f"-height={height}", *pcm_args,
    )
    frame_encoder = [perl, work / "scdcinepakencodeframe", "-tilesglob=image*.png.bin"]
    if args.palettes == 2:
        mux += ("-palettes=2",)
        frame_encoder.append("-palettes=2")
    if smooth:
        with (attempt / "read-plan.txt").open("wb") as stream:
            run(*mux, "-readplan", "-cinepaktiledatas=image*.png", stdout=stream, cwd=attempt)
        frame_encoder.append("-budgetplan=read-plan.txt")

    for i, dither in enumerate(dithers):
        print(f"Preparing {len(frames)} frames at {width}x{height}, dithering {dither}", flush=True)
        with ProcessPoolExecutor(
            max_workers=min(8, cpu_count, len(frames)),
            initializer=init_frame_worker, initargs=(env,),
        ) as workers:
            prepare = partial(prepare_frame, dithering=dither, palettes=args.palettes)
            for _ in workers.map(prepare, frames):
                pass
        if smooth:
            stabilize_palettes(frames, args.palettes)

        # Reserve strict mode for attempts with another dithering option available.
        can_retry = i + 1 < len(dithers)
        budget_options = ["-allowbudgetoverrun"] if smooth and not can_retry else []
        status = run(*frame_encoder, *budget_options, cwd=attempt, check=False)
        if status.returncode == 3 and can_retry:
            continue
        status.check_returncode()
        break

    print(f"Selected {width}x{height} at {args.fps:f} fps, dithering {dither}", flush=True)
    with (attempt / "VIDEO.ASM").open("wb") as stream:
        run(*mux, stdout=stream, cwd=attempt)
    run(perl, work / "scdasm", "VIDEO.ASM", "../make_cd/VIDEO.CIN", cwd=attempt)
    report_stream(cd / "VIDEO.CIN", len(frames), warn_on_budget=smooth)


def convert(args):
    video = args.file.resolve(strict=True)
    if not video.is_file():
        raise ValueError(f"Expected a video file: {video}")
    output_dir = args.output_dir.resolve()
    names = ("VIDEO_US", "VIDEO_JP", "VIDEO_EU") if args.region == "all" else ("VIDEO",)
    image_names = [f"{name}.{extension}" for name in names for extension in ("ISO", "CUE")]
    for name in image_names:
        target = output_dir / name
        if target.exists():
            raise FileExistsError(f"Output file already exists: {target}")

    env = tool_environment()
    tools = {}
    for name in ("ffmpeg", "ffprobe", "perl", "asmx"):
        tools[name] = shutil.which(name, path=env["PATH"])
        if not tools[name]:
            raise ValueError(f"{name} was not found. See the setup instructions.")

    with tempfile.TemporaryDirectory(prefix="segacd-") as temp:
        work = Path(temp)
        cd = work / "make_cd"
        cd.mkdir()
        for name in CD_FILES:
            shutil.copyfile(SOURCE / "make_cd" / name, cd / name)
        for name in ("scdwav2pcm", "scdcinepakencodeframe", "scdcinepakencode", "scdasm"):
            shutil.copyfile(SOURCE / name, work / name)

        def run(*command, cwd=work, check=True, **kwargs):
            return subprocess.run(command, cwd=cwd, env=env, check=check, **kwargs)

        ffmpeg = (tools["ffmpeg"], "-nostdin", "-hide_banner", "-loglevel", "error", "-i", video)
        audio_stream = run(
            tools["ffprobe"], "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=index", "-of", "csv=p=0", video, stdout=subprocess.PIPE,
        ).stdout.strip()
        pcm_args = []
        if audio_stream:
            print("Extracting audio", flush=True)
            run(*ffmpeg, "-vn", "-c:a", "pcm_u8", "-ac", "1", "-ar", "16276", "pcm.wav")
            run(tools["perl"], "scdwav2pcm", "pcm.wav", "pcm.pcm")
            pcm_args.append("-pcmfile=../pcm.pcm")

        perl = tools["perl"]
        encode_movie(args, work, cd, ffmpeg, perl, pcm_args, run, env)
        print("Building disc images", flush=True)
        run(perl, "scdmake", f"-country={args.region}", cwd=cd)
        images = [cd / name for name in image_names]
        for image in images:
            if not image.is_file() or not image.stat().st_size:
                raise ValueError(f"Disc builder did not produce {image.name}")
        return publish_images(images, output_dir)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, required=True, help="input video file")
    parser.add_argument("--fps", type=frame_rate, default=Decimal(8), help="output frames per second (default: 8)")
    parser.add_argument("--region", choices=("U", "J", "E", "all"), default="U")
    parser.add_argument("--dithering", choices=("none", "r", "fs", "2x2", "4x2", "4x4"),
                        help="force a dither mode (smooth tries 2x2, then none by default)")
    parser.add_argument("--palettes", type=int, choices=(1, 2), default=1,
                        help="usable palettes per frame, one per 8x8 tile (default: 1)")
    parser.add_argument("--size", type=frame_size, help="force tile-aligned frame size, e.g. 192x144")
    parser.add_argument("--playback", choices=("smooth", "legacy"), default="smooth",
                        help="use CD and frame size budgets (default: smooth)")
    parser.add_argument(
        "--output-dir", type=Path, default=Path.cwd(),
        help="destination for ISO and CUE files (default: current directory)",
    )
    args = parser.parse_args()
    try:
        for image in convert(args):
            print(image)
    except (OSError, ValueError, InvalidOperation, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Conversion failed: {error}\n")


if __name__ == "__main__":
    main()
