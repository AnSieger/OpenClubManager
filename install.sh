#!/bin/sh
set -eu
OCM_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec sh "$OCM_ROOT/ocm" install "$@"
