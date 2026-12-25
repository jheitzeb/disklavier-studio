#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
PORT="${PORT:-8088}"

echo "=========================================="
echo "  Disklavier Studio"
echo "=========================================="
echo ""

# Find Python 3 (prefer Homebrew or system python3)
PY=""
for cand in /opt/homebrew/bin/python3 /usr/local/bin/python3 "$(command -v python3 2>/dev/null || true)"; do
  if [ -n "$cand" ] && [ -x "$cand" ]; then
    PY="$cand"
    break
  fi
done

if [ -z "$PY" ]; then
  echo "Python 3 is not installed on this Mac yet."
  echo "Installing Apple Command Line Tools (which includes Python 3)..."
  xcode-select --install || true
  echo ""
  echo "After the pop-up finishes installing, double-click 'Start Disklavier Studio.command' again!"
  echo "Press any key to close..."
  read -r -n 1
  exit 1
fi

# Create isolated virtualenv on first run
if [ ! -d ".venv" ]; then
  echo "First-time setup: creating local Python environment..."
  "$PY" -m venv .venv
fi

VENV_PY="$(pwd)/.venv/bin/python"

# Install lightweight dependencies if missing
if ! "$VENV_PY" -c "import fastapi, uvicorn, cryptography, smb, multipart" >/dev/null 2>&1; then
  echo "First-time setup: installing Disklavier Studio packages (takes ~15 seconds)..."
  "$VENV_PY" -m pip install --upgrade pip --quiet
  "$VENV_PY" -m pip install -r requirements.txt --quiet
fi

HOST_IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "localhost")
LOCAL_HOST=$(scutil --get LocalHostName 2>/dev/null || hostname -s)

echo ""
echo "Disklavier Studio is starting!"
echo "  On this Mac:         http://localhost:${PORT}"
echo "  On iPhone / iPad:    http://${LOCAL_HOST}.local:${PORT}"
echo "  Direct Wi-Fi IP:     http://${HOST_IP}:${PORT}"
echo ""
echo "Leave this window open while controlling the piano."
echo "Press Ctrl+C to stop."
echo ""

# Open browser automatically after 2 seconds
(sleep 2 && open "http://localhost:${PORT}") &

exec "$VENV_PY" -m backend.serve
