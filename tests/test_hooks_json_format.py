"""Tests for Codex hooks.json format produced by HookInstaller.

These tests define the EXPECTED schema. Run against ~/.codex/hooks.json
after CodeIsland installs hooks.
"""
import json
import os

import pytest

HOOKS_JSON_PATH = os.path.expanduser("~/.codex/hooks.json")
EXPECTED_EVENTS = [
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "TaskStarted",
    "TaskComplete",
    "TurnAborted",
]


@pytest.fixture
def hooks_json():
    """Load hooks.json — skip if not installed yet."""
    if not os.path.exists(HOOKS_JSON_PATH):
        pytest.skip("~/.codex/hooks.json not found — run CodeIsland first")
    with open(HOOKS_JSON_PATH) as f:
        return json.load(f)


class TestHooksJsonFormat:
    """Validate hooks.json matches Codex CLI expected schema."""

    def test_has_top_level_hooks_key(self, hooks_json):
        """Root must be { "hooks": { ... } }, not flat event names."""
        assert "hooks" in hooks_json, (
            f"Missing top-level 'hooks' key. Got keys: {list(hooks_json.keys())}"
        )

    def test_all_events_registered(self, hooks_json):
        hooks = hooks_json["hooks"]
        for event in EXPECTED_EVENTS:
            assert event in hooks, f"Missing event: {event}"

    def test_event_entry_has_matcher_and_hooks(self, hooks_json):
        """Each event -> array of { "matcher": str, "hooks": [...] }."""
        hooks = hooks_json["hooks"]
        for event in EXPECTED_EVENTS:
            entries = hooks[event]
            assert isinstance(entries, list), f"{event} should be a list"
            for entry in entries:
                assert "matcher" in entry, f"{event} entry missing 'matcher'"
                assert "hooks" in entry, f"{event} entry missing 'hooks'"

    def test_hook_entry_has_type_and_command(self, hooks_json):
        """Each hook -> { "type": "command", "command": "..." }."""
        hooks = hooks_json["hooks"]
        for event in EXPECTED_EVENTS:
            for matcher_group in hooks[event]:
                for h in matcher_group["hooks"]:
                    assert h.get("type") == "command", (
                        f"{event}: hook missing type='command'"
                    )
                    assert "codeisland-state.py" in h.get("command", ""), (
                        f"{event}: hook command doesn't reference codeisland-state.py"
                    )

    def test_no_duplicate_hooks(self, hooks_json):
        """Running install twice should not duplicate entries."""
        hooks = hooks_json["hooks"]
        for event in EXPECTED_EVENTS:
            commands = []
            for mg in hooks[event]:
                for h in mg["hooks"]:
                    commands.append(h.get("command", ""))
            codeisland_count = sum(
                1 for c in commands if "codeisland-state.py" in c
            )
            assert codeisland_count == 1, (
                f"{event}: found {codeisland_count} codeisland hooks (expected 1)"
            )
