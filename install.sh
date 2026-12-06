#!/bin/bash
# Stands MeshFu up as a container on Linux, or on Windows inside WSL 2.
#
#   ./install.sh                 into ~/meshfu, on port 8200
#   ./install.sh --dir /srv/meshfu --port 8443
#   ./install.sh --listen 127.0.0.1   answer on this machine only (for use behind a web server of your own)
#   ./install.sh --yes           ask nothing (for a script)
#
# Run it from a copy of the MeshFu source (this folder). It builds the image, makes the install folder with a
# compose.yaml and an empty data folder, starts MeshFu, and waits until it answers. The install folder is the whole
# install: to move it, stop MeshFu, copy the folder to another machine, and run "docker compose up -d" there
# (or this script again with the same --dir).
#
# What it needs: Docker (or Docker Desktop on Windows, with its WSL integration on). On Debian, Ubuntu and Fedora it
# offers to install Docker from the system's own packages. It changes nothing else on the machine.

DIR="$HOME/meshfu"; PORT=8200; YES=0; LISTEN=0.0.0.0
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --listen) LISTEN="$2"; shift 2 ;;
    --yes|-y) YES=1; shift ;;
    -h|--help) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1 (see --help)"; exit 2 ;;
  esac
done
SRC="$(cd "$(dirname "$0")" && pwd)"
say() { printf '\n== %s\n' "$*"; }
fail() { printf '\nNot installed: %s\n' "$*" >&2; exit 1; }
ask() { [ "$YES" = 1 ] && return 0; printf '%s [y/N] ' "$1"; read -r a; [ "$a" = y ] || [ "$a" = Y ]; }

case "$PORT" in ''|*[!0-9]*) fail "--port takes a number." ;; esac
case "$LISTEN" in *[!0-9a-fA-F.:]*|'') fail "--listen takes an address of this machine, for example 127.0.0.1." ;; esac
[ -f "$SRC/Dockerfile" ] && [ -d "$SRC/meshfu" ] || fail "run this from a copy of the MeshFu source (Dockerfile not found beside this script)."
[ "$(uname -s)" = Linux ] || fail "this script is for Linux and for WSL 2 on Windows. On Windows, open your WSL distribution and run it there."

WSL=0
if grep -qi microsoft /proc/version 2>/dev/null; then
  WSL=1
  grep -qi 'wsl2' /proc/sys/kernel/osrelease 2>/dev/null || fail "this is WSL 1, which cannot run containers. Convert the distribution to WSL 2 (in PowerShell: wsl --set-version <name> 2)."
  case "$DIR" in /mnt/*) fail "choose a folder inside WSL (for example ~/meshfu), not one on a Windows drive: the database does not work reliably there." ;; esac
fi

# ---- Docker
if ! command -v docker >/dev/null 2>&1; then
  if [ "$WSL" = 1 ]; then
    fail "Docker was not found. Install Docker Desktop on Windows and switch on its WSL integration for this distribution (Settings > Resources > WSL integration), then run this again."
  fi
  say "Docker is not installed."
  if command -v apt-get >/dev/null 2>&1; then PKG="sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 || sudo apt-get install -y docker.io docker-compose-plugin"
  elif command -v dnf >/dev/null 2>&1; then PKG="sudo dnf install -y moby-engine docker-compose || sudo dnf install -y docker docker-compose"
  else fail "install Docker with this system's package manager, then run this again."; fi
  echo "It can be installed from this system's own packages with:"; echo "  $PKG"
  ask "Install Docker now?" || fail "Docker is needed."
  sh -c "$PKG" || fail "Docker could not be installed."
  sudo systemctl enable --now docker 2>/dev/null
fi
D="docker"
if ! docker info >/dev/null 2>&1; then
  if sudo -n docker info >/dev/null 2>&1 || { [ "$YES" = 0 ] && sudo docker info >/dev/null 2>&1; }; then D="sudo docker"
  else fail "Docker is installed but does not answer. Start it (sudo systemctl start docker; on Windows, start Docker Desktop), or add this account to the docker group."; fi
fi
$D compose version >/dev/null 2>&1 || fail "Docker Compose is missing. Install the package docker-compose-v2 (or docker-compose-plugin), then run this again."
DESKTOP=0
$D info --format '{{.OperatingSystem}}' 2>/dev/null | grep -qi 'docker desktop' && DESKTOP=1

# ---- the install folder
say "Installing into $DIR (port $PORT)"
mkdir -p "$DIR/data" || fail "the folder $DIR could not be made."
DIR="$(cd "$DIR" && pwd)"
if [ -f "$DIR/compose.yaml" ]; then
  echo "A compose.yaml is already there: it is kept as it is (this looks like an install that was moved here, or an update)."
else
  if [ "$DESKTOP" = 1 ]; then
    # Docker Desktop runs containers in its own small machine: there is no host network or host devices to hand in,
    # so MeshFu's port is published and the machine is reached by the name Docker Desktop gives it.
    cat > "$DIR/compose.yaml" <<YAML
# MeshFu under Docker Desktop (written by install.sh). The whole install is this folder: this file and data/.
services:
  meshfu:
    image: meshfu
    restart: unless-stopped
    user: "0:0"
    ports: ["${PORT}:${PORT}"]
    extra_hosts: ["host.docker.internal:host-gateway"]
    environment:
      MESHFU_PORT: "${PORT}"
      MESHFU_TLS: "self"
      MESHFU_LOCAL_HOST: "host.docker.internal"
    volumes:
      - ./data:/data
      - /var/run/docker.sock:/var/run/docker.sock
YAML
  else
    cat > "$DIR/compose.yaml" <<YAML
# MeshFu (written by install.sh). The whole install is this folder: this file and data/.
# The container is privileged and holds the Docker socket: it has full control of this machine (see docs/CONTAINER.md).
services:
  meshfu:
    image: meshfu
    restart: unless-stopped
    init: true
    stop_grace_period: 30s
    privileged: true
    user: "0:0"
    network_mode: host
    environment:
      MESHFU_HOST: "${LISTEN}"
      MESHFU_PORT: "${PORT}"
      MESHFU_TLS: "self"
    volumes:
      - ./data:/data
      - /dev:/dev
      - /run/dbus:/run/dbus:ro
      - /var/run/docker.sock:/var/run/docker.sock
      - /etc/localtime:/etc/localtime:ro
    logging:
      options: {max-size: "10m", max-file: "3"}
YAML
  fi
fi

# ---- build and start
say "Building the MeshFu image (a few minutes the first time)"
$D build -q -t meshfu "$SRC" >/dev/null || fail "the image could not be built. Run:  $D build -t meshfu $SRC   to see why."
say "Starting MeshFu"
( cd "$DIR" && $D compose up -d ) || fail "the container could not be started."
printf 'Waiting for it to answer'
ok=0
for _ in $(seq 1 40); do
  if curl -ksf -m 3 -o /dev/null "https://127.0.0.1:${PORT}/api/config" 2>/dev/null; then ok=1; break; fi
  printf '.'; sleep 3
done
echo
[ "$ok" = 1 ] || fail "MeshFu was started but does not answer on port ${PORT} yet. Look at:  cd $DIR && $D compose logs --tail 50"

ADDR="$(hostname -I 2>/dev/null | awk '{print $1}')"
say "MeshFu is running."
echo "  On this machine:    https://localhost:${PORT}/"
[ "$WSL" = 1 ] && echo "  From Windows:       https://localhost:${PORT}/   (the same address, in a Windows browser)"
[ "$WSL" = 0 ] && [ -n "$ADDR" ] && [ "$LISTEN" = 0.0.0.0 ] && echo "  From the network:   https://${ADDR}:${PORT}/"
echo "  The browser will warn about the certificate the first time: MeshFu made it for itself."
echo "  The first visit makes the administrator account. After that, MeshFu offers to install a TAK server (optional)."
echo
echo "  Everything is in:   $DIR"
echo "  Stop:               cd $DIR && $D compose down"
echo "  Start again:        cd $DIR && $D compose up -d"
echo "  Move:               stop it, copy $DIR to the other machine, start it there."
if [ "$WSL" = 1 ]; then
  echo
  echo "  On Windows: USB radios are not seen inside WSL until they are attached with usbipd (usbipd-win). Radios on"
  echo "  the network, MQTT and the TAK servers work without that. Bluetooth radios are not available under WSL."
fi
