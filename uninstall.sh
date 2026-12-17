#!/usr/bin/env bash
# Removes Claude Buddy's hooks from ~/.claude/settings.json (backed up first), its launcher and autostart.
set -euo pipefail
dir=$(cd "$(dirname "$0")" && pwd)
settings="$HOME/.claude/settings.json"
hook="$dir/hook.sh"
if [ -f "$settings" ]; then
  cp "$settings" "$settings.bak-claude-buddy-$(date +%Y%m%d%H%M%S)"
  tmp=$(mktemp)
  jq --arg cmd "$hook" '
    if .hooks then
      .hooks |= (map_values(map(.hooks |= map(select(.command != $cmd))) | map(select(.hooks | length > 0)))
                 | with_entries(select(.value | length > 0)))
      | if .hooks == {} then del(.hooks) else . end
    else . end' "$settings" > "$tmp"
  mv "$tmp" "$settings"
  echo "Hooks removed from $settings."
fi
rm -f "$HOME/.local/share/applications/claude-buddy.desktop" "$HOME/.config/autostart/claude-buddy.desktop"
pkill -f "$dir/buddy.py" 2>/dev/null || true
echo "Claude Buddy uninstalled. Your settings ($HOME/.config/claude-buddy-linux) were kept."
