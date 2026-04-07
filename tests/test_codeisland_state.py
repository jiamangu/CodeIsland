"""Tests for codeisland-state.py hook script."""
import importlib.util
import os

import pytest

# Load the script as a module (no package structure)
SCRIPT_PATH = os.path.join(
    os.path.dirname(__file__),
    "..",
    "ClaudeIsland",
    "Resources",
    "codeisland-state.py",
)
spec = importlib.util.spec_from_file_location("hook", SCRIPT_PATH)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


# --- detect_cli ---


class TestDetectCli:
    """CLI type detection based on stdin JSON fields."""

    def test_codex_detected_by_transcript_path(self):
        data = {
            "hook_event_name": "SessionStart",
            "session_id": "s1",
            "cwd": "/tmp",
            "transcript_path": "/path/to/transcript",
        }
        assert hook.detect_cli(data) == "codex"

    def test_codex_detected_by_model(self):
        data = {
            "hook_event_name": "PreToolUse",
            "session_id": "s1",
            "cwd": "/tmp",
            "model": "gpt-5.4",
        }
        assert hook.detect_cli(data) == "codex"

    def test_codex_detected_by_exclusive_event(self):
        """TaskStarted/TaskComplete/TurnAborted are Codex-only events."""
        for event in ("TaskStarted", "TaskComplete", "TurnAborted"):
            data = {"hook_event_name": event, "session_id": "s1", "cwd": "/tmp"}
            assert hook.detect_cli(data) == "codex", f"Failed for {event}"

    def test_claude_detected_by_exclusive_event(self):
        for event in (
            "PermissionRequest",
            "SessionEnd",
            "SubagentStop",
            "PreCompact",
            "Notification",
        ):
            data = {"hook_event_name": event, "session_id": "s1", "cwd": "/tmp"}
            assert hook.detect_cli(data) == "claude", f"Failed for {event}"

    def test_shared_event_defaults_to_claude(self):
        """Shared events without Codex-specific fields default to claude."""
        data = {"hook_event_name": "Stop", "session_id": "s1", "cwd": "/tmp"}
        assert hook.detect_cli(data) == "claude"

    def test_claude_event_with_model_field_still_claude(self):
        """PermissionRequest with a 'model' field must NOT be misclassified as Codex.
        Event name takes priority over field heuristics."""
        data = {
            "hook_event_name": "PermissionRequest",
            "session_id": "s1",
            "cwd": "/tmp",
            "model": "gpt-5.4",
        }
        assert hook.detect_cli(data) == "claude"

    def test_claude_event_with_transcript_path_still_claude(self):
        """SessionEnd with transcript_path must still be classified as claude."""
        data = {
            "hook_event_name": "SessionEnd",
            "session_id": "s1",
            "cwd": "/tmp",
            "transcript_path": "/some/path",
        }
        assert hook.detect_cli(data) == "claude"

    def test_codex_event_without_discriminator_fields(self):
        """TaskStarted without transcript_path/model is still codex (event name wins)."""
        data = {"hook_event_name": "TaskStarted", "session_id": "s1", "cwd": "/tmp"}
        assert hook.detect_cli(data) == "codex"


# --- map_status ---


class TestMapStatus:
    """Event-to-status mapping for both CLIs."""

    @pytest.mark.parametrize(
        "event,expected",
        [
            ("UserPromptSubmit", "processing"),
            ("PreToolUse", "running_tool"),
            ("PostToolUse", "processing"),
            ("SessionStart", "waiting_for_input"),
            ("Stop", "waiting_for_input"),
        ],
    )
    def test_shared_events(self, event, expected):
        assert hook.map_status(event, {}, "claude") == expected
        assert hook.map_status(event, {}, "codex") == expected

    @pytest.mark.parametrize(
        "event,expected",
        [
            ("PermissionRequest", "waiting_for_approval"),
            ("SubagentStop", "waiting_for_input"),
            ("SessionEnd", "ended"),
            ("PreCompact", "compacting"),
        ],
    )
    def test_claude_only_events(self, event, expected):
        assert hook.map_status(event, {}, "claude") == expected

    # Codex-only events — will FAIL before fix
    def test_task_started_maps_to_processing(self):
        assert hook.map_status("TaskStarted", {}, "codex") == "processing"

    def test_task_complete_maps_to_waiting(self):
        assert hook.map_status("TaskComplete", {}, "codex") == "waiting_for_input"

    def test_turn_aborted_maps_to_waiting(self):
        assert hook.map_status("TurnAborted", {}, "codex") == "waiting_for_input"

    def test_notification_idle_prompt(self):
        data = {"notification_type": "idle_prompt"}
        assert hook.map_status("Notification", data, "claude") == "waiting_for_input"

    def test_notification_permission_prompt_skipped(self):
        data = {"notification_type": "permission_prompt"}
        assert hook.map_status("Notification", data, "claude") is None

    def test_unknown_event_returns_unknown(self):
        assert hook.map_status("SomeRandomEvent", {}, "claude") == "unknown"
        assert hook.map_status("SomeRandomEvent", {}, "codex") == "unknown"

    def test_notification_unknown_type(self):
        """Notification with unknown notification_type returns 'notification'."""
        data = {"notification_type": "some_new_type"}
        assert hook.map_status("Notification", data, "claude") == "notification"

    def test_notification_missing_type(self):
        """Notification without notification_type returns 'notification'."""
        assert hook.map_status("Notification", {}, "claude") == "notification"


# --- normalize_event ---


class TestNormalizeEvent:
    """Unified HookEvent format output."""

    def test_codex_includes_cli_type(self):
        data = {
            "hook_event_name": "SessionStart",
            "session_id": "s1",
            "cwd": "/tmp",
            "transcript_path": "/t",
            "model": "gpt-5.4",
        }
        result = hook.normalize_event(data, "codex")
        assert result["cli_type"] == "codex"
        assert result["transcript_path"] == "/t"
        assert result["model"] == "gpt-5.4"

    def test_claude_includes_cli_type(self):
        data = {"hook_event_name": "SessionStart", "session_id": "s1", "cwd": "/tmp"}
        result = hook.normalize_event(data, "claude")
        assert result["cli_type"] == "claude"
        assert "transcript_path" not in result
        assert "model" not in result

    def test_tool_fields_included_for_pre_tool_use(self):
        data = {
            "hook_event_name": "PreToolUse",
            "session_id": "s1",
            "cwd": "/tmp",
            "tool_name": "Bash",
            "tool_input": {"command": "ls"},
            "tool_use_id": "tu-1",
            "model": "gpt-5.4",
        }
        result = hook.normalize_event(data, "codex")
        assert result["tool"] == "Bash"
        assert result["tool_input"] == {"command": "ls"}
        assert result["tool_use_id"] == "tu-1"

    def test_skip_notification_permission_prompt(self):
        data = {
            "hook_event_name": "Notification",
            "session_id": "s1",
            "cwd": "/tmp",
            "notification_type": "permission_prompt",
        }
        result = hook.normalize_event(data, "claude")
        assert result is None

    def test_codex_task_started_normalizes(self):
        data = {
            "hook_event_name": "TaskStarted",
            "session_id": "s1",
            "cwd": "/tmp",
            "transcript_path": "/t",
        }
        result = hook.normalize_event(data, "codex")
        assert result is not None
        assert result["event"] == "TaskStarted"
        assert result["status"] == "processing"

    def test_codex_task_complete_normalizes(self):
        data = {
            "hook_event_name": "TaskComplete",
            "session_id": "s1",
            "cwd": "/tmp",
            "transcript_path": "/t",
        }
        result = hook.normalize_event(data, "codex")
        assert result is not None
        assert result["status"] == "waiting_for_input"

    def test_unknown_event_normalizes_with_unknown_status(self):
        data = {"hook_event_name": "FutureEvent", "session_id": "s1", "cwd": "/tmp"}
        result = hook.normalize_event(data, "claude")
        assert result is not None
        assert result["status"] == "unknown"
        assert result["event"] == "FutureEvent"

    def test_empty_data_defaults(self):
        """Minimal input: missing most fields should not crash."""
        data = {"hook_event_name": "Stop"}
        result = hook.normalize_event(data, "claude")
        assert result is not None
        assert result["session_id"] == "unknown"
        assert result["cwd"] == ""
        assert result["status"] == "waiting_for_input"
