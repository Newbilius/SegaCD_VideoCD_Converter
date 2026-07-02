#!/bin/sh
export PATH=$PATH:$(pwd)

show_help() {
    cat << EOF
Usage:
  ./convert.sh --file <file> [options]

Required:
  --file <file>       Input video file

Optional:
  --fps <number>          Frames per second (default: 10)
  --region <value>        Region: U, J, E, all (default: U)
  --dithering <value>    Dithering mode (default: 2x2)

Available dither modes:
  none  - no dithering
  r     - Riemersma dithering
  fs    - Floyd-Steinberg dithering
  2x2   - ordered 2x2
  4x2   - ordered 4x2
  4x4   - ordered 4x4
EOF
}

# Default values
file=""
fps=10
region="U"
dithering="2x2"

# Parse arguments
while [ $# -gt 0 ]; do
    case "$1" in
        --file=*)
            file="${1#*=}"
            ;;
        --file)
            shift
            [ $# -gt 0 ] && file="$1"
            ;;
        --fps=*)
            fps="${1#*=}"
            ;;
        --fps)
            shift
            [ $# -gt 0 ] && fps="$1"
            ;;
        --region=*)
            region="${1#*=}"
            ;;
        --region)
            shift
            [ $# -gt 0 ] && region="$1"
            ;;
        --dithering=*)
            dithering="${1#*=}"
            ;;
        --dithering)
            shift
            [ $# -gt 0 ] && dithering="$1"
            ;;
        *)
            # Ignore unknown params
            ;;
    esac
    shift
done

# file is required
if [ -z "$file" ]; then
    show_help
    exit 1
fi

# for logging
date

# clean up
./clear.sh
rm -f make_cd/*.CIN
rm -f make_cd/*.ISO
rm -f make_cd/*.CUE
rm -f make_cd/SCDMAKE.INC

# extract 16276 hz audio (this is the rate PCM is played back)
ffmpeg -i $file -acodec pcm_u8 -ac 1 -ar 16276 pcm.wav

# extract pngs frames
ffmpeg -i $file -vcodec png -s 256x192 -r $fps image%05d.png

# convert wav to sega cd pcm
perl scdwav2pcm pcm.wav pcm.pcm

# reduce the number of colors
python3 scdimgvdppalette.py -dither=$dithering *.png

# convert each image to sega VDP tile data, create pallete and image binary files
parallel 'echo {}; python3 scdimg2tile.py scdimgvdppalette_{} -bintiles={}.bin -binpal=paldata{}.bin' ::: image*.png

# covert binary format images to frames
perl scdcinepakencodeframe image*.png.bin

# frame duration = 600/FPS*16276/16000
# baserate = 600
# time to play 600 ticks is 16000/16276 seconds
frameDurationResult=$(echo "scale=5; 600/$fps*16276/16000" | bc)
perl scdcinepakencode -frameduration=$frameDurationResult -width=256 -height=192 -pcmfile=pcm.pcm > VIDEO.ASM

# assemble to make the movie
perl scdasm VIDEO.ASM VIDEO.CIN

# make the iso
mv VIDEO.CIN make_cd/VIDEO.CIN
cd make_cd
perl scdmake -country=$region

# clean up
cd ..
rm -f SP.BIN
rm -f SP.LST
./clear.sh

# for logging
date