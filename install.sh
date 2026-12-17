#!/usr/bin/env bash
# Installs Claude Buddy (Linux): adds the hook to ~/.claude/settings.json (backed up first),
# adds an app launcher and starts the buddy at login.
set -euo pipefail
dir=$(cd "$(dirname "$0")" && pwd)
settings="$HOME/.claude/settings.json"
hook="$dir/hook.sh"
events=(SessionStart UserPromptSubmit PreToolUse PermissionRequest PostToolUse PostToolUseFailure
        Notification SubagentStart SubagentStop PreCompact PostCompact Stop StopFailure SessionEnd)
command -v jq >/dev/null || { echo "Please install jq first: sudo apt install jq"; exit 1; }
chmod +x "$hook" "$dir/buddy.py"
mkdir -p "$HOME/.claude"
[ -f "$settings" ] || echo '{}' > "$settings"
cp "$settings" "$settings.bak-claude-buddy-$(date +%Y%m%d%H%M%S)"
tmp=$(mktemp)
jq --arg cmd "$hook" --argjson evs "$(printf '%s\n' "${events[@]}" | jq -R . | jq -s .)" '
  reduce $evs[] as $e (.;
    if ((.hooks[$e] // []) | any(.[].hooks[]?; .command == $cmd)) then .
    else .hooks[$e] = ((.hooks[$e] // []) + [{"hooks":[{"type":"command","command":$cmd,"timeout":5}]}])
    end)' "$settings" > "$tmp"
mv "$tmp" "$settings"
echo "Hooks added to $settings (backup saved next to it)."

desktop="[Desktop Entry]
Type=Application
Name=Claude Buddy
Comment=Animated desktop buddy for your Claude Code sessions
Exec=/usr/bin/python3 $dir/buddy.py
Icon=face-smile
Terminal=false
Categories=Utility;
X-GNOME-Autostart-enabled=true"
mkdir -p "$HOME/.local/share/applications" "$HOME/.config/autostart"
printf '%s\n' "$desktop" > "$HOME/.local/share/applications/claude-buddy.desktop"
printf '%s\n' "$desktop" > "$HOME/.config/autostart/claude-buddy.desktop"
echo "Launcher added, and Claude Buddy will start at login."
if ! curl -s -m 1 -o /dev/null "http://127.0.0.1:${CLAUDE_BUDDY_PORT:-47822}/health"; then
  nohup /usr/bin/python3 "$dir/buddy.py" >/dev/null 2>&1 &
  echo "Claude Buddy started."
fi
