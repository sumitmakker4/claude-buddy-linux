#!/usr/bin/env bash
# Claude Code hook for Claude Buddy (Linux). Sends only the fields the buddy needs (no prompts,
# tool inputs or output) to 127.0.0.1 in the background, and always exits 0 with no output,
# so it can never slow down or break Claude Code.
port=${CLAUDE_BUDDY_PORT:-47822}
payload=$(cat)
command -v jq >/dev/null || exit 0
body=$(jq -c '{hook_event_name, session_id, cwd, notification_type, message, tool_name, error}
              | with_entries(select(.value != null))' <<<"$payload" 2>/dev/null) || exit 0
(
  curl -s -m 2 -o /dev/null -X POST -H 'Content-Type: application/json' \
    --data-binary "$body" "http://127.0.0.1:$port/event"
) >/dev/null 2>&1 &
exit 0
