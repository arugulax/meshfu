#!/bin/bash
# Start the development server on this machine's network address, with the pretend radio offered.
# Usage: ./run-dev.sh ADDRESS [PORT]     Map tiles: set MULTIMESH_TILES before calling, if there is a tile server.
cd "$(dirname "$0")"
mkdir -p data && chmod 700 data
MESHFU_DATA="$PWD/data" MESHFU_HOST="${1:-127.0.0.1}" MESHFU_PORT="${2:-8211}" MESHFU_DEMO=1 exec .venv/bin/meshfu
