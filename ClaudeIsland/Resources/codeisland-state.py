#!/usr/bin/env python3
"""
Code Island Hook — CLI-agnostic state reporter
Supports both Claude Code and Codex CLI.
- Sends session state to CodeIsland.app via Unix socket
- For Claude Code PermissionRequest: waits for user decision from the app
"""
import json
import os
import socket
import sys

SOCKET_PATH = "/tmp/codeisland.sock"
TIMEOUT_SECONDS = 300  # 5 minutes for permission decisions


def get_tty():
    """Get the TTY of the parent CLI process"""
    import subprocess

    ppid = os.getppid()

    try:
        result = subprocess.run(
            ["ps", "-p", str(ppid), "-o", "tty="],
            capture_output=True,
            text=True,
            timeout=2
        )
        tty = result.stdout.strip()
        if tty and tty != "??" and tty != "-":
            if not tty.startswith("/dev/"):
                tty = "/dev/" + tty
            return tty
    except Exception:
        pass

    try:
        return os.ttyname(sys.stdin.fileno())
    except (OSError, AttributeError):
        pass
    try:
        return os.ttyname(sys.stdout.fileno())
    except (OSError, AttributeError):
        pass
    return None


def detect_cli(data):
    """Detect which CLI invoked this hook based on stdin JSON fields.

    Codex CLI provides 'transcript_path' and 'model' fields that Claude Code
    does not. Claude Code has events (PermissionRequest, SessionEnd, etc.)
    that Codex lacks.
    """
    # 1. Exclusive event names take priority over field heuristics.
    #    This prevents misclassification when payloads contain unexpected fields
    #    (e.g., a Claude PermissionRequest with a "model" field).
    event = data.get("hook_event_name")
    if event in ("TaskStarted", "TaskComplete", "TurnAborted"):
        return "codex"
    if event in (
        "PermissionRequest", "SessionEnd", "SubagentStop", "PreCompact", "Notification"
    ):
        return "claude"
    # 2. For shared events, use field heuristics (Codex sends transcript_path/model).
    if "transcript_path" in data or "model" in data:
        return "codex"
    # 3. Shared events without Codex-specific fields — default to claude (backward compatible)
    return "claude"


def map_status(event, data, cli_type):
    """Map hook event to CodeIsland status string."""
    if event == "UserPromptSubmit":
        return "processing"

    elif event == "PreToolUse":
        return "running_tool"

    elif event == "PostToolUse":
        return "processing"

    elif event == "PermissionRequest":
        # Claude Code only
        return "waiting_for_approval"

    elif event == "Notification":
        # Claude Code only
        notification_type = data.get("notification_type")
        if notification_type == "permission_prompt":
            return None  # Skip — PermissionRequest hook handles this
        elif notification_type == "idle_prompt":
            return "waiting_for_input"
        else:
            return "notification"

    elif event == "Stop":
        return "waiting_for_input"

    elif event == "SubagentStop":
        # Claude Code only
        return "waiting_for_input"

    elif event == "SessionStart":
        return "waiting_for_input"

    elif event == "SessionEnd":
        # Claude Code only
        return "ended"

    elif event == "PreCompact":
        # Claude Code only
        return "compacting"

    elif event == "TaskStarted":
        # Codex only
        return "processing"

    elif event == "TaskComplete":
        # Codex only
        return "waiting_for_input"

    elif event == "TurnAborted":
        # Codex only
        return "waiting_for_input"

    return "unknown"


def normalize_event(data, cli_type):
    """Normalize CLI-specific stdin JSON into unified HookEvent format."""
    event = data.get("hook_event_name", "")
    pid = os.getppid()
    tty = get_tty()

    state = {
        "session_id": data.get("session_id", "unknown"),
        "cwd": data.get("cwd", ""),
        "event": event,
        "pid": pid,
        "tty": tty,
        "cli_type": cli_type,
    }

    # Tool-related fields (field names are the same across both CLIs)
    if event in ("PreToolUse", "PostToolUse", "PermissionRequest"):
        state["tool"] = data.get("tool_name")
        state["tool_input"] = data.get("tool_input", {})
        tool_use_id = data.get("tool_use_id")
        if tool_use_id:
            state["tool_use_id"] = tool_use_id

    # Codex-specific fields (pass through for Swift-side use)
    if cli_type == "codex":
        if "transcript_path" in data:
            state["transcript_path"] = data["transcript_path"]
        if "model" in data:
            state["model"] = data["model"]

    # Claude Code notification fields
    if event == "Notification":
        state["notification_type"] = data.get("notification_type")
        state["message"] = data.get("message")

    # Map status
    status = map_status(event, data, cli_type)
    if status is None:
        return None  # Signal to skip this event
    state["status"] = status

    return state


def send_event(state):
    """Send event to app via Unix socket, return response if any."""
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(TIMEOUT_SECONDS)
        sock.connect(SOCKET_PATH)
        sock.sendall(json.dumps(state).encode())

        # For permission requests, wait for response
        if state.get("status") == "waiting_for_approval":
            response = sock.recv(4096)
            sock.close()
            if response:
                return json.loads(response.decode())
        else:
            sock.close()

        return None
    except (socket.error, OSError, json.JSONDecodeError):
        return None


def handle_claude_permission(state, response):
    """Handle Claude Code PermissionRequest response — output JSON to stdout."""
    if response:
        decision = response.get("decision", "ask")
        reason = response.get("reason", "")

        if decision == "allow":
            output = {
                "hookSpecificOutput": {
                    "hookEventName": "PermissionRequest",
                    "decision": {"behavior": "allow"},
                }
            }
            print(json.dumps(output))
            sys.exit(0)

        elif decision == "deny":
            output = {
                "hookSpecificOutput": {
                    "hookEventName": "PermissionRequest",
                    "decision": {
                        "behavior": "deny",
                        "message": reason or "Denied by user via CodeIsland",
                    },
                }
            }
            print(json.dumps(output))
            sys.exit(0)

    # No response or "ask" — let Claude Code show its normal UI
    sys.exit(0)


def main():
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError:
        sys.exit(1)

    cli_type = detect_cli(data)
    state = normalize_event(data, cli_type)

    # None means skip this event (e.g., Notification/permission_prompt)
    if state is None:
        sys.exit(0)

    # Claude Code PermissionRequest — bidirectional socket flow
    if cli_type == "claude" and state.get("status") == "waiting_for_approval":
        response = send_event(state)
        handle_claude_permission(state, response)
        return

    # All other events — fire and forget
    send_event(state)


if __name__ == "__main__":
    main()
