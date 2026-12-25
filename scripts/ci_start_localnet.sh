#!/usr/bin/env bash
# CI only (never on a laptop): start the official localnet at the capture's digest, or at
# $LNL_LOCALNET_IMAGE when set (Upstream watch: the newest image; docs/CI.md).
# $1: the image's fast_runtime argument, True (0.25 s blocks, default) or False.
set -euo pipefail
IMAGE=${LNL_LOCALNET_IMAGE:-$(python3 -c "import json; print(json.load(open('src/localnet_lite/defaults/localnet_capture.json'))['image']['digest'])")}
echo "image: $IMAGE (fast_runtime=${1:-True})"
docker run -d --name local_chain -p 9944:9944 -p 9945:9945 "$IMAGE" "${1:-True}"
for i in $(seq 1 120); do
  if curl -fsS -H 'Content-Type: application/json' \
      -d '{"id":1,"jsonrpc":"2.0","method":"chain_getHeader","params":[]}' \
      http://127.0.0.1:9944 | grep -q '"number"'; then
    echo "RPC up after ${i}x2 s"; exit 0
  fi
  sleep 2
done
docker logs --tail 80 local_chain; exit 1
