#!/bin/sh
set -eu
# Uses the separate production configuration and backs up its install key too.
: "${AGE_RECIPIENT:?Set AGE_RECIPIENT to your age public recipient}"
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$script_dir/production.py" backup --recipient "$AGE_RECIPIENT"
