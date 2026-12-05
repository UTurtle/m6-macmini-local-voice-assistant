#!/bin/zsh
set -u
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

echo "=== [1] launchd services ==="
launchctl list | grep -E "ai\.local\.|ai\.hermes\." || true

echo "=== [2] Splash (:8000) ==="
curl -sf http://127.0.0.1:8000/v1/models && echo "" || echo "SPLASH_DOWN"

echo "=== [3] mlx-audio (:8001) ==="
curl -sf http://127.0.0.1:8001/v1/models && echo "" || echo "MLX_AUDIO_DOWN"

echo "=== [4] Memory & Swap ==="
sysctl -n vm.swapusage
memory_pressure 2>/dev/null | grep -i "free percentage" || true

echo "=== [5] Hermes Gateway & Cron ==="
hermes gateway status 2>&1 | head -n 12 || true
hermes cron status 2>&1 | head -n 12 || true
