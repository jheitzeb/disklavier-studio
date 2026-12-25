#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8088}"
HOST_IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "localhost")
echo "Starting Disklavier Studio..."
echo "  Local:   http://localhost:${PORT}"
echo "  Network: http://${HOST_IP}:${PORT}"
exec python3 -m backend.serve
