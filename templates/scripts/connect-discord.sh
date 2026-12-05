#!/bin/zsh
set -euo pipefail
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

echo "=== Connect Discord Bot to Local Hermes Gateway ==="
echo "Enable Message Content Intent and Server Members Intent in Discord Developer Portal first."
printf "DISCORD_BOT_TOKEN: "
read -rs BOT_TOKEN
echo ""
printf "DISCORD_ALLOWED_USERS (comma-separated numeric Discord User IDs): "
read -r ALLOWED_USERS
printf "DISCORD_HOME_CHANNEL (optional numeric channel ID, press Enter to skip): "
read -r HOME_CH

if [ -z "$BOT_TOKEN" ] || [ -z "$ALLOWED_USERS" ]; then
  echo "Error: DISCORD_BOT_TOKEN and DISCORD_ALLOWED_USERS are required."
  exit 1
fi

ENV_FILE="$HOME/.hermes/.env"
mkdir -p "$HOME/.hermes"
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"

PY_BIN="$HOME/.hermes/hermes-agent/venv/bin/python"
[ -x "$PY_BIN" ] || PY_BIN="$(command -v python3)"

"$PY_BIN" - "$ENV_FILE" "$BOT_TOKEN" "$ALLOWED_USERS" "$HOME_CH" <<'PY'
import sys
from pathlib import Path

env_path = Path(sys.argv[1])
updates = {
    "VOICE_TOOLS_OPENAI_KEY": "local-mlx-audio",
    "STT_OPENAI_BASE_URL": "http://127.0.0.1:8001/v1",
    "DISCORD_BOT_TOKEN": sys.argv[2],
    "DISCORD_ALLOWED_USERS": sys.argv[3],
}
if sys.argv[4]:
    updates["DISCORD_HOME_CHANNEL"] = sys.argv[4]

lines = env_path.read_text().splitlines() if env_path.exists() else []
out = []
seen = set()
for line in lines:
    stripped = line.strip()
    matched = False
    for k, v in updates.items():
        if stripped.startswith(f"{k}=") or stripped.startswith(f"# {k}="):
            if k not in seen:
                out.append(f"{k}={v}")
                seen.add(k)
            matched = True
            break
    if not matched:
        out.append(line)

for k, v in updates.items():
    if k not in seen:
        out.append(f"{k}={v}")

env_path.write_text("\n".join(out) + "\n")
PY
chmod 600 "$ENV_FILE"

echo "Saved ~/.hermes/.env (chmod 600). Restarting Hermes gateway..."
hermes gateway restart
sleep 2
hermes gateway status
