#!/bin/bash
# Put the current build in front of people on the development server: the page is copied to its own folder first,
# so that later rebuilds for testing never change what a running server is handing out.
# Usage: ./deploy-dev.sh ADDRESS [PORT]   (settings such as MESHFU_TILES are taken from the environment)
cd "$(dirname "$0")"
mkdir -p data && chmod 700 data
rm -rf data/static-next && cp -r meshfu/static data/static-next
# stop the running server: asked politely first, then made to (open pages keep a polite stop waiting forever)
for pid in $(ps -eo pid,args | awk '$3 == "'"$PWD"'/.venv/bin/meshfu" {print $1}'); do kill "$pid"; done
sleep 4
for pid in $(ps -eo pid,args | awk '$3 == "'"$PWD"'/.venv/bin/meshfu" {print $1}'); do kill -9 "$pid"; done
sleep 1
rm -rf data/static-live && mv data/static-next data/static-live
MESHFU_STATIC="$PWD/data/static-live" MESHFU_DATA="$PWD/data" MESHFU_HOST="${1:-127.0.0.1}" MESHFU_PORT="${2:-8211}" MESHFU_DEMO=1 nohup "$PWD/.venv/bin/meshfu" >> data/server.log 2>&1 &
