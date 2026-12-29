#!/bin/bash
# Tries a clean install in a pretend home: a router, a phone and this server, in a container that has no internet.
#   tests/run.sh [Ubuntu version, 26.04 if left out]          needs Docker; takes about two minutes
set -euo pipefail
export MSYS_NO_PATHCONV=1; HERE=$(cd "$(dirname "$0")" && (pwd -W 2>/dev/null || pwd)); V=${1:-26.04}; BOX=homenet-test-${V//./-}
docker build -q -t "homenet-test:$V" --build-arg "RELEASE=$V" "$HERE" >/dev/null
trap 'docker rm -f "$BOX" >/dev/null 2>&1' EXIT
docker run -d --name "$BOX" --hostname homeserver --network none --memory 700m --cgroupns private --tmpfs /run --tmpfs /tmp --cap-add NET_ADMIN --cap-add NET_RAW --cap-add SYS_ADMIN \
  --security-opt apparmor=unconfined --security-opt seccomp=unconfined -v "$HERE/..:/repo:ro" "homenet-test:$V" >/dev/null
docker exec "$BOX" bash /repo/tests/home.sh
