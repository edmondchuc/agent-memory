# Agent integrations

Start with the [CLI and memory store](../../README.md#quick-start). Choose one startup rule to avoid duplicate discovery. The quick start rule calls the CLI directly. If your agent supports skills, you can use the [shared skill](../../skills/agent-memory/SKILL.md) and its startup instruction instead.

- [Codex](codex.md) covers local sessions, linked worktrees and Codex Cloud tasks.

For another agent, follow the [session workflow](../../SPEC.md#8-session-behaviour) and [integration requirements](../../SPEC.md#9-integration-requirements). A harness that can run shell commands can use the CLI directly. Automatic discovery depends on the harness and its configuration.

## Session startup

In a primary local read-write session, run these commands in the target project. **For read-only inspection, skip the first command.** Sync can publish pending edits. It also fetches corrections and deletions even when you have no local changes to share.

```sh
agent-memory sync --if-linked
agent-memory bootstrap --cwd "$PWD" --role primary
```

If sync fails, report the failure and continue with local bootstrap. Treat the available memories as potentially stale. Bootstrap returns a listing or pointer for the current project only. Read relevant concepts with `agent-memory get ID`. Outside a project, skip memory access.

The task owner handles retrieval and updates. Delegated or nested agents should skip memory access. Roles are caller declarations and a child can inherit earlier conversation context. Only use memories appropriate to share with the selected model.
