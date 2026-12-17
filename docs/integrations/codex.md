# Using agent-memory with Codex

Codex can use the shared skill and a short startup instruction without a plugin or hooks. The CLI never edits your Codex configuration.

## Install the skill

[Install the CLI and initialise the store](../../README.md#quick-start) first. Make sure Codex can run `agent-memory` on its `PATH` and has access to the intended memory home. If you set `AGENT_MEMORY_HOME`, use the same value in your shell and Codex.

If you installed with `uv tool`, save the [shared skill](../../skills/agent-memory/SKILL.md) as `$HOME/.agents/skills/agent-memory/SKILL.md`. Create the directory if needed. If the file already exists, compare the two copies and preserve any local edits.

If you have the agent-memory source checkout, you can install the skill from its root with these commands. They stop before copying if the destination already exists.

```sh
mkdir -p "${HOME:?Set HOME before installing}/.agents/skills" &&
  mkdir "$HOME/.agents/skills/agent-memory" &&
  cp skills/agent-memory/SKILL.md "$HOME/.agents/skills/agent-memory/"
```

Codex discovers [user skills](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills) in `$HOME/.agents/skills`. The skill directory is separate from the memory store.

## Add the startup instruction

Codex looks for [global instructions](https://learn.chatgpt.com/docs/agent-configuration/agents-md#how-codex-discovers-guidance) in `$CODEX_HOME`, which defaults to `~/.codex`. A non-empty `AGENTS.override.md` takes precedence over `AGENTS.md`. Add the following section to the effective file, preserving existing instructions. If you use a temporary override, make sure your base file has the rule when you return to it.

```markdown
## Persistent memory

Skip memory when delegated, nested, disabled or unsure of your role.
Use the agent-memory skill at the start of an interactive task you own.
For independent cloud tasks, use it only with the cloud role and a
linked project. For scheduled tasks, use it only with the scheduled
role, a linked project and an explicit access mode. Both use only
their linked project. Skip other background sessions.

Respect read-only mode. In read-write sessions, maintain durable
memories throughout the session. When delegating, pass only the facts
needed for the task and handle any memory updates yourself.

If agent-memory is unavailable, continue working normally.
```

Start a fresh session. If the skill is missing from the skill selector, check the installed file and restart Codex. `agent-memory doctor` checks only the runtime and memory store. Verify that Codex uses the skill by inspecting its CLI calls.

## Codex Cloud

Use a private task home and install the CLI, skill and instruction in the cloud environment. Each independent task needs its own memory checkout. For Git access, use the environment's configured authentication. Check that the running task can fetch from and push to the private memory repository. Access to the source project alone may be insufficient. See [Codex Cloud environments](https://learn.chatgpt.com/docs/environments/cloud-environments).

1. During setup, before enabling the restricted task role, [link the project](../git-sync.md#link-a-project) from its source checkout. Linking immediately publishes existing project concepts. Use a disposable memory remote and synthetic memories for testing.
2. Set `AGENT_MEMORY_ROLE=cloud` in the task environment. Set `AGENT_MEMORY_PROJECT` to the linked key, such as `rdflib`. Use `AGENT_MEMORY_MODE=read-only` for local inspection without refresh or publication.
3. Before the workspace expires, check `agent-memory sync status` and report pending commits or conflicts. A local commit in a disposable workspace can be lost.

For explicitly configured scheduled tasks use `AGENT_MEMORY_ROLE=scheduled`, a linked key and an explicit mode. Delegated agents and nested sessions skip access. A full-context fork can still inherit memory from the conversation. Prefer fresh contexts and give children only the facts they need.

## Verify the integration

Live Codex and Codex Cloud acceptance checks remain pending. Use an isolated store for these checks.

- Start a primary session in a disposable project. Ask for an ordinary task without mentioning memory. Check that the skill runs `bootstrap` and, in read-write mode, `sync --if-linked` first.
- Give a durable project correction. In an independent session in a linked worktree, ask for a task affected by it and verify the correction is applied. An unlinked clone should receive no project memories.
- Verify that delegated agents (including fresh and full-context forks), nested sessions, ambiguous roles and unconfigured background or scheduled tasks make no memory calls, reads or writes. Distinguish inherited conversation content from new access.
- For an explicitly configured scheduled task, check that the skill runs automatically for the linked project alone. In read-only mode expect bootstrap without sync or writes. In read-write mode expect sync before bootstrap.
- Resume a task and check that discovery repeats only if the project changed or relevant context was lost.
- For Cloud, test local-to-cloud and cloud-to-local changes, independent concurrent edits, conflict handling and project isolation using the [sync acceptance checks](../../SPEC.md#124-acceptance-checks-for-project-synchronisation).

## Remove the integration

Remove only the startup section and the skill copy you installed. Leave unrelated instructions, settings, the memory store and any unpublished commits intact. The standalone CLI remains usable.
