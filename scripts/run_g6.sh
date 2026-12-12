#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
python=${G6_PYTHON:-/opt/anaconda3/bin/python}
if [ ! -x "$python" ]; then python=python3; fi
if { [ "$#" -eq 0 ] || { [ "$#" -eq 1 ] && [ "$1" = "--first-slot" ]; }; } && [ ! -f .env ]; then
    common=$(git rev-parse --path-format=absolute --git-common-dir)
    config=$(dirname "$common")/.env
    if [ -f "$config" ]; then set -- "$@" --env-file "$config"; fi
fi
exec env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 "$python" -B \
    -m responsivegpt.interface.g6_dev05_operator run "$@"
