#!/bin/sh
set -eu
converter_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$converter_dir/convert.py" --output-dir "$converter_dir/make_cd" "$@"
