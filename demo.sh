#!/usr/bin/env bash
# Plays fake events so you can watch every state: ./demo.sh
port=${CLAUDE_BUDDY_PORT:-47822}
send() { curl -s -o /dev/null -X POST -H 'Content-Type: application/json' --data-binary "$1" "http://127.0.0.1:$port/event"; }
s='"session_id":"demo","cwd":"/home/demo/my-project"'
echo "working";   send "{\"hook_event_name\":\"UserPromptSubmit\",$s}"; sleep 4
echo "needs you"; send "{\"hook_event_name\":\"PermissionRequest\",\"tool_name\":\"Bash\",$s}"; sleep 5
echo "working";   send "{\"hook_event_name\":\"PostToolUse\",$s}"; sleep 3
echo "done";      send "{\"hook_event_name\":\"Stop\",$s}"; sleep 5
echo "error";     send "{\"hook_event_name\":\"UserPromptSubmit\",$s}"; send "{\"hook_event_name\":\"StopFailure\",\"error\":\"server_error\",$s}"; sleep 4
echo "idle";      send "{\"hook_event_name\":\"SessionEnd\",$s}"
