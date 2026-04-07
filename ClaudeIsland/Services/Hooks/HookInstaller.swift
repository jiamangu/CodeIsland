//
//  HookInstaller.swift
//  ClaudeIsland
//
//  Auto-installs Claude Code hooks on app launch
//

import Foundation

struct HookInstaller {

    /// Install hook script and update settings for all supported CLIs on app launch
    static func installIfNeeded() {
        let claudeDir = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".claude")
        let hooksDir = claudeDir.appendingPathComponent("hooks")
        let pythonScript = hooksDir.appendingPathComponent("codeisland-state.py")
        let settings = claudeDir.appendingPathComponent("settings.json")

        try? FileManager.default.createDirectory(
            at: hooksDir,
            withIntermediateDirectories: true
        )

        if let bundled = Bundle.main.url(forResource: "codeisland-state", withExtension: "py") {
            try? FileManager.default.removeItem(at: pythonScript)
            try? FileManager.default.copyItem(at: bundled, to: pythonScript)
            try? FileManager.default.setAttributes(
                [.posixPermissions: 0o755],
                ofItemAtPath: pythonScript.path
            )
        }

        // Claude Code hooks via settings.json
        updateSettings(at: settings)

        // Codex CLI hooks via hooks.json (only if ~/.codex/ exists)
        installCodexHooksIfNeeded(scriptPath: pythonScript)
    }

    private static func updateSettings(at settingsURL: URL) {
        var json: [String: Any] = [:]
        if let data = try? Data(contentsOf: settingsURL),
           let existing = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            json = existing
        }

        let python = detectPython()
        let command = "\(python) ~/.claude/hooks/codeisland-state.py"
        let hookEntry: [[String: Any]] = [["type": "command", "command": command]]
        let hookEntryWithTimeout: [[String: Any]] = [["type": "command", "command": command, "timeout": 86400]]
        let withMatcher: [[String: Any]] = [["matcher": "*", "hooks": hookEntry]]
        let withMatcherAndTimeout: [[String: Any]] = [["matcher": "*", "hooks": hookEntryWithTimeout]]
        let withoutMatcher: [[String: Any]] = [["hooks": hookEntry]]
        let preCompactConfig: [[String: Any]] = [
            ["matcher": "auto", "hooks": hookEntry],
            ["matcher": "manual", "hooks": hookEntry]
        ]

        var hooks = json["hooks"] as? [String: Any] ?? [:]

        let hookEvents: [(String, [[String: Any]])] = [
            ("UserPromptSubmit", withoutMatcher),
            ("PreToolUse", withMatcher),
            ("PostToolUse", withMatcher),
            ("PermissionRequest", withMatcherAndTimeout),
            ("Notification", withMatcher),
            ("Stop", withoutMatcher),
            ("SubagentStop", withoutMatcher),
            ("SessionStart", withoutMatcher),
            ("SessionEnd", withoutMatcher),
            ("PreCompact", preCompactConfig),
        ]

        for (event, config) in hookEvents {
            if var existingEvent = hooks[event] as? [[String: Any]] {
                let hasOurHook = existingEvent.contains { entry in
                    if let entryHooks = entry["hooks"] as? [[String: Any]] {
                        return entryHooks.contains { h in
                            let cmd = h["command"] as? String ?? ""
                            return cmd.contains("codeisland-state.py")
                        }
                    }
                    return false
                }
                if !hasOurHook {
                    existingEvent.append(contentsOf: config)
                    hooks[event] = existingEvent
                }
            } else {
                hooks[event] = config
            }
        }

        json["hooks"] = hooks

        if let data = try? JSONSerialization.data(
            withJSONObject: json,
            options: [.prettyPrinted, .sortedKeys]
        ) {
            try? data.write(to: settingsURL)
        }
    }

    /// Check if hooks are currently installed
    static func isInstalled() -> Bool {
        let claudeDir = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".claude")
        let settings = claudeDir.appendingPathComponent("settings.json")

        guard let data = try? Data(contentsOf: settings),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let hooks = json["hooks"] as? [String: Any] else {
            return false
        }

        for (_, value) in hooks {
            if let entries = value as? [[String: Any]] {
                for entry in entries {
                    if let entryHooks = entry["hooks"] as? [[String: Any]] {
                        for hook in entryHooks {
                            if let cmd = hook["command"] as? String,
                               cmd.contains("codeisland-state.py") {
                                return true
                            }
                        }
                    }
                }
            }
        }
        return false
    }

    // MARK: - Codex CLI Hooks

    /// Install hooks for Codex CLI if ~/.codex/ directory exists
    private static func installCodexHooksIfNeeded(scriptPath: URL) {
        let codexDir = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".codex")

        // Only install if user has Codex CLI configured
        var isDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: codexDir.path, isDirectory: &isDir),
              isDir.boolValue else {
            return
        }

        let hooksFile = codexDir.appendingPathComponent("hooks.json")
        let python = detectPython()
        let command = "\(python) ~/.claude/hooks/codeisland-state.py"

        // Codex hooks.json format: { "hooks": { "EventName": [{ "matcher": "", "hooks": [{ "type": "command", "command": "..." }] }] } }
        var root: [String: Any] = [:]
        if let data = try? Data(contentsOf: hooksFile),
           let existing = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            root = existing
        }

        var hooks = root["hooks"] as? [String: Any] ?? [:]
        let hookEntry: [String: Any] = ["type": "command", "command": command]

        let codexEvents = [
            "SessionStart", "UserPromptSubmit", "PreToolUse",
            "PostToolUse", "Stop", "TaskStarted", "TaskComplete", "TurnAborted"
        ]

        for event in codexEvents {
            if var matchers = hooks[event] as? [[String: Any]] {
                let hasOurHook = matchers.contains { matcher in
                    if let matcherHooks = matcher["hooks"] as? [[String: Any]] {
                        return matcherHooks.contains { h in
                            let cmd = h["command"] as? String ?? ""
                            return cmd.contains("codeisland-state.py")
                        }
                    }
                    return false
                }
                if !hasOurHook {
                    matchers.append(["matcher": "", "hooks": [hookEntry]])
                    hooks[event] = matchers
                }
            } else {
                hooks[event] = [["matcher": "", "hooks": [hookEntry]]]
            }
        }

        root["hooks"] = hooks

        if let data = try? JSONSerialization.data(
            withJSONObject: root,
            options: [.prettyPrinted, .sortedKeys]
        ) {
            try? data.write(to: hooksFile)
        }
    }

    /// Check if Codex hooks are installed
    static func isCodexInstalled() -> Bool {
        let hooksFile = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".codex")
            .appendingPathComponent("hooks.json")

        guard let data = try? Data(contentsOf: hooksFile),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let hooks = root["hooks"] as? [String: Any] else {
            return false
        }

        for (_, value) in hooks {
            if let matchers = value as? [[String: Any]] {
                for matcher in matchers {
                    if let matcherHooks = matcher["hooks"] as? [[String: Any]] {
                        for hook in matcherHooks {
                            if let cmd = hook["command"] as? String,
                               cmd.contains("codeisland-state.py") {
                                return true
                            }
                        }
                    }
                }
            }
        }
        return false
    }

    /// Uninstall Codex hooks from hooks.json
    static func uninstallCodex() {
        let hooksFile = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".codex")
            .appendingPathComponent("hooks.json")

        guard let data = try? Data(contentsOf: hooksFile),
              var root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              var hooks = root["hooks"] as? [String: Any] else {
            return
        }

        for (event, value) in hooks {
            if var matchers = value as? [[String: Any]] {
                matchers = matchers.compactMap { matcher -> [String: Any]? in
                    guard var matcherHooks = matcher["hooks"] as? [[String: Any]] else {
                        return matcher
                    }
                    matcherHooks.removeAll { h in
                        let cmd = h["command"] as? String ?? ""
                        return cmd.contains("codeisland-state.py")
                    }
                    if matcherHooks.isEmpty {
                        return nil
                    }
                    var updated = matcher
                    updated["hooks"] = matcherHooks
                    return updated
                }
                if matchers.isEmpty {
                    hooks.removeValue(forKey: event)
                } else {
                    hooks[event] = matchers
                }
            }
        }

        if hooks.isEmpty {
            root.removeValue(forKey: "hooks")
        } else {
            root["hooks"] = hooks
        }

        if root.isEmpty {
            try? FileManager.default.removeItem(at: hooksFile)
        } else if let data = try? JSONSerialization.data(
            withJSONObject: root,
            options: [.prettyPrinted, .sortedKeys]
        ) {
            try? data.write(to: hooksFile)
        }
    }

    // MARK: - Claude Code Uninstall

    /// Uninstall hooks from settings.json and remove script
    static func uninstall() {
        let claudeDir = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".claude")
        let hooksDir = claudeDir.appendingPathComponent("hooks")
        let pythonScript = hooksDir.appendingPathComponent("codeisland-state.py")
        let settings = claudeDir.appendingPathComponent("settings.json")

        try? FileManager.default.removeItem(at: pythonScript)

        // Also clean up Codex hooks
        uninstallCodex()

        guard let data = try? Data(contentsOf: settings),
              var json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              var hooks = json["hooks"] as? [String: Any] else {
            return
        }

        for (event, value) in hooks {
            if var entries = value as? [[String: Any]] {
                entries = entries.compactMap { entry -> [String: Any]? in
                    guard var entryHooks = entry["hooks"] as? [[String: Any]] else {
                        return entry
                    }
                    entryHooks.removeAll { hook in
                        let cmd = hook["command"] as? String ?? ""
                        return cmd.contains("codeisland-state.py")
                    }
                    if entryHooks.isEmpty {
                        return nil
                    }
                    var updated = entry
                    updated["hooks"] = entryHooks
                    return updated
                }

                if entries.isEmpty {
                    hooks.removeValue(forKey: event)
                } else {
                    hooks[event] = entries
                }
            }
        }

        if hooks.isEmpty {
            json.removeValue(forKey: "hooks")
        } else {
            json["hooks"] = hooks
        }

        if let data = try? JSONSerialization.data(
            withJSONObject: json,
            options: [.prettyPrinted, .sortedKeys]
        ) {
            try? data.write(to: settings)
        }
    }

    private static func detectPython() -> String {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/which")
        process.arguments = ["python3"]
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice

        do {
            try process.run()
            process.waitUntilExit()
            if process.terminationStatus == 0 {
                return "python3"
            }
        } catch {}

        return "python"
    }
}
