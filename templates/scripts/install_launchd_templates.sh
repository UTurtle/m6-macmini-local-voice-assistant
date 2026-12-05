#!/bin/zsh
set -euo pipefail

# Renders templates/launchd/*.plist with the current user's $HOME and checks them with plutil.
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs/splash" "$HOME/Library/Logs/mlx-audio" "$HOME/.local/bin"

for plist in ai.local.splash.plist ai.local.mlx-audio.plist; do
  SRC="$REPO_ROOT/templates/launchd/$plist"
  DST="$HOME/Library/LaunchAgents/$plist"
  sed "s|__HOME__|$HOME|g" "$SRC" > "$DST"
  plutil -lint "$DST"
  echo "Installed $DST"
done

cp "$REPO_ROOT/templates/scripts/assistant-healthcheck.sh" "$HOME/.local/bin/assistant-healthcheck.sh"
cp "$REPO_ROOT/templates/scripts/connect-discord.sh" "$HOME/.local/bin/connect-discord.sh"
chmod +x "$HOME/.local/bin/assistant-healthcheck.sh" "$HOME/.local/bin/connect-discord.sh"

echo "Done. Load services with:"
echo "  launchctl bootstrap gui/\$(id -u) ~/Library/LaunchAgents/ai.local.splash.plist"
echo "  launchctl bootstrap gui/\$(id -u) ~/Library/LaunchAgents/ai.local.mlx-audio.plist"
