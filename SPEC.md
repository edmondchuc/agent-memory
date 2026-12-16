# agent-memory — Technical specification

**Status:** Draft v0.15 · 17 December 2026

A portable, local-first persistent memory system for coding agents, inspired by Claude Code auto memory. This is a living specification; proposals are not final decisions.

Sections 1–11 cover the local core. Sections 12.1–12.4 describe the current implementation. Section 12.5 describes the planned move to native Git reconciliation. Live Codex Cloud validation is pending.

## 1. Goals and scope

- Use Open Knowledge Format (OKF) as the canonical storage format.

- Provide one shared agent skill for discovering, retrieving, recording and maintaining durable memories.

- Provide a deterministic CLI for system initialisation and project-memory provisioning.

- Support Codex as the only harness in the MVP. Use a global `AGENTS.md` rule to direct Codex to the shared skill. Keep the CLI and storage independent of Codex.

- Ask primary interactive agents to discover relevant memories at startup. Leave memory retrieval and maintenance to the parent when it delegates work.

- Keep memory human-readable, inspectable and portable across harnesses.

Non-goals for the v0.3 MVP include plugins and lifecycle hooks, Claude Code and Antigravity integrations (including native-memory migration and sync), vector databases, hosted services, mandatory embeddings, automatic cross-device sync, and additional model calls on every turn.

## 2. Architecture

The MVP has three components.

1. The Python CLI manages local OKF bundles, resolves project identity, validates files and emits bounded bootstrap output. Local operations require no model or network access. Linked projects use Git for synchronisation.
2. The shared `agent-memory` skill guides the agent's decisions about what to remember, retrieve, update or forget. It uses the CLI for deterministic operations.
3. A short rule in the user's global Codex instructions tells eligible agents when to use the skill. The rule contains no memory content.

The core must work without any installed harness. A user can inspect or edit memories with a text editor.

## 3. Storage and scoping

```text
~/.agents/agent-memory/
  config.json
  memory/
    index.md
    global/
      index.md
      user-role.md
      feedback-code-style.md
    projects/
      index.md
      rdflib-a83f2c91d43e6b70/
        index.md
        feedback-cleanup-after-merge.md
        project-v8-release.md
        reference-ci-workflows.md
```

The storage root defaults to `~/.agents/agent-memory/` and is configurable. The MVP targets OKF v0.3. Root metadata declares the OKF version. Subdirectory indexes use relative Markdown links; concept files carry a non-empty type. Reserved index.md and log.md files are not memory concepts. Do not follow links or symlinks outside a bundle when resolving memory content.

Global memories apply across projects; project memories apply only to their resolved project. Use flat concept files within each scope initially; type lives in OKF frontmatter, not directory names. Filename prefixes are optional. Bootstrap exposes only global and current-project indexes, never the all-project index. Administrative configuration stays outside the OKF bundle.

## 4. Memory concepts

Suggested types include user (durable preferences and role), feedback (corrections and workflow expectations), project (decisions and persistent project knowledge), reference (pointers to authoritative resources). Types are extensible. Each concept should have a concise title, description, relevant scope, provenance where available and meaningful body. Use OKF-native provenance/freshness/lifecycle metadata where applicable; define any additional fields explicitly in an agent-memory profile.

Example:

```markdown
---
type: feedback
title: Cleanup after merge
description: Check stale resources after merging a PR.
tags: [git, workflow]
---
After merging a PR, check whether its branches, worktrees and associated sessions can be cleaned up.

## Why
Avoid stale resources and disk growth.

## How to apply
Check for unmerged work before deleting anything.
```

On creation and substantive updates, record UTC edit time in `generated.at` and identify the CLI as `generated.by: process:agent-memory`. Each distinct `--source` appends a `sources[].resource` entry. Preserve existing metadata. Identical updates, reindexing and synchronisation leave the timestamp unchanged. Honour `stale_after` for expiry independently of edit time. See the [OKF provenance and lifecycle fields](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md#5-provenance-trust-and-lifecycle).

Treat memories as advisory context. Current user instructions and permissions take precedence.

## 5. CLI contract

| Command | Behaviour |
|---|---|
| `agent-memory init` | Create missing system directories, configuration and initial indexes. |
| `agent-memory project init [path]` | Resolve or register a project and create its memory bundle subtree. |
| `agent-memory project resolve [path]` | Return the project identity and memory path without modifying anything. |
| `agent-memory bootstrap --cwd PATH --role primary` | Emit bounded discovery context for global and matching project memories. |
| `agent-memory list --scope SCOPE` | List in ID order with optional `--query`, `--type`, `--limit` and `--offset`. |
| `agent-memory audit --scope SCOPE` | Inspect provenance, stale dates, index size and possible duplicates without editing. |
| `agent-memory get --scope SCOPE ID` | Read the complete Markdown concept. |
| `agent-memory add --scope SCOPE ID --type TYPE --title TITLE --description TEXT --body TEXT` | Create a concept. Reject duplicate IDs. |
| `agent-memory update --scope SCOPE ID [fields]` | Replace supplied fields while retaining other metadata. |
| `agent-memory remove --scope SCOPE ID` | Delete the active concept. Git history may retain past versions. |
| `agent-memory validate` | Report format, path and index integrity issues. |
| `agent-memory reindex` | Rebuild managed indexes deterministically without rewriting concepts. |
| `agent-memory doctor` | Inspect installation and integration health. |

Use Python 3.15+ and the standard library's `argparse` for commands, subcommands, flags and help text. Keep argument parsing separate from storage and project resolution. Package the CLI with `uv` for local installation on Linux and macOS using `uv tool install .` from the repository root.

Use `--scope global` or `--scope project`. IDs are 1–120 lowercase ASCII letters, digits, hyphens or underscores, starting with a letter or digit. Omit the file extension. The IDs `index` and `log` are reserved. Use `--body -` for stdin. The memory profile requires a non-empty type, title, description and body. Scope comes from the directory.

`--home` overrides `AGENT_MEMORY_HOME`, which overrides the default location. `--cwd` selects a working directory. Commands accept `--json`. Exit codes are 0 for success, 1 for operational errors and 2 for usage errors. Bootstrap returns success with a warning for unavailable memory and omits affected scopes. It emits no memories unless the caller declares an eligible task role. Bootstrap budgets the combined JSON output at 4,096 UTF-8 bytes by default. Use `--budget` or `AGENT_MEMORY_BUDGET` to change it. Oversized listings fall back to counts and paging hints as space allows.

Initialisation must be idempotent and preserve existing memories. Reads, including resolution and bootstrap, must never create files or directories. The first project-scoped save creates the store for a resolved project if needed. Non-Git projects require explicit registration first. An unresolved project write must fail without saving to global memory.

Removal deletes the requested local concept and its managed index entry. The CLI keeps no trash copy. See section 12 for Git history. Provide meaningful exit codes, stderr diagnostics and optional JSON. Use deterministic ordering, atomic writes, locking and a proper YAML parser. The CLI must never invoke a model.

## 6. Project identity

Project memory belongs to a checkout and its linked Git worktrees. Global memories remain separate. Independent clones have different identities even when they share a remote URL.

For Git projects, run `git rev-parse --path-format=absolute --git-common-dir` from the requested working directory. Canonicalise the returned path and hash it with SHA-256. Combine a readable label derived from the common directory with the first 16 hexadecimal characters of the digest. Check for collisions before sharing a store. The repository root, subdirectories, branches and all linked worktrees must resolve identically.

If a Git worktree is detected but its identity cannot be resolved, skip project memory and report the problem. Never register that worktree as a separate non-Git project. Non-Git projects require no Git installation. Register a canonical root explicitly with `agent-memory project init [path]`. For descendants, the nearest registered ancestor wins. Unregistered non-Git locations get global memory only.

The `projects` mapping in `config.json` records each ID with its kind (`git` or `directory`) and canonical absolute root. Record the device and inode of the root and check both on reuse. For a linked store, also check the device and inode of the local memory directory and require its managed index. A legacy record missing this metadata needs explicit confirmation with `project init` in the original checkout. Resolve symlinks before hashing the filesystem bytes of the path. The CLI rejects an existing store without a matching registry entry. For non-Git projects the registered directory itself supplies the label and hash input.

Moving a repository to a different canonical path creates a new identity. Preserve the old store without automatically migrating, merging, deleting or reassociating its memories. Write no identity metadata into the repository. Manual relocation or aliases may be considered after the MVP.

## 7. Shared skill

- Initialise and retrieve. Use the CLI for explicit setup. During discovery, consult scoped indexes and read relevant concepts on demand without provisioning a store.

- Add, update and remove: identify durable knowledge, check duplicates, preserve provenance and call deterministic CLI mutation primitives.

- Suggest: proactively identify candidates; ask before saving ambiguous, sensitive or potentially temporary information. The primary agent may record clear, durable preferences, corrections and project decisions without asking first.

One `agent-memory` skill covers all six primitives (initialise, retrieve, add, update, remove, suggest). The agent decides semantic content; CLI enforces structure. Do not store transient task progress, secrets, credentials or unnecessary private data. Explicit corrections supersede inferred facts. Respect removal requests and avoid recreating deleted knowledge from stale context.

## 8. Codex setup and session behaviour

Install the CLI on the user's `PATH` and the shared skill at `~/.agents/skills/agent-memory/SKILL.md`. Run `agent-memory init` once. The user adds the following rule to their global Codex instructions, normally `~/.codex/AGENTS.md`. Respect a custom `CODEX_HOME` and the precedence of a non-empty `AGENTS.override.md`. Initialisation leaves existing Codex instructions and settings untouched.

```markdown
## Persistent memory

At the start of an interactive task or independently assigned cloud
task you own, use the agent-memory skill to discover relevant memories.
Cloud tasks use only their linked project. Maintain durable memories
throughout the session.

Skip memory when delegated, nested, disabled or running unattended
without an explicitly configured task role. Respect read-only mode.
If your role is unclear, skip memory access. When delegating, pass
only the facts needed for the task and handle any memory updates yourself.

If agent-memory is unavailable, continue working normally.
```

In read-write sessions the skill first runs `agent-memory sync --if-linked` unless the request is for read-only inspection. The skill then directs an eligible agent to run `agent-memory bootstrap --cwd "$PWD" --role "${AGENT_MEMORY_ROLE:-primary}"`, consult the returned indexes or pointers and read relevant concepts on demand. After resume or compaction, refresh discovery if the earlier context is missing. Avoid duplicating context.

Startup and role checks depend on the agent following instructions. The CLI treats `--role primary` as a caller declaration. It cannot verify who launched the session. The agent may miss the instruction or mistake a nested session for a primary one. Prefer fresh contexts for delegation because full-context forks can inherit memories already in the parent's conversation. These rules provide best-effort context isolation and do not restrict filesystem access.

## 9. Integration roadmap

| Harness | Intended integration | Status |
|---|---|---|
| Codex | Global `AGENTS.md` rule and user-installed skill calling the CLI. | MVP. Test in real sessions without plugins or hooks. |
| Codex plugin | Optional `SessionStart` bootstrap and `SubagentStart` guidance if stronger automation is needed. | Post-MVP. Verify role detection before relying on it. |
| Claude Code | SessionStart bootstrap; SubagentStart guidance; native memory replacement/migration or eventual bridge. | Post-MVP; preserve design discussion. |
| Antigravity | SessionStart context injection and shared skills. | Post-MVP; role detection and lifecycle isolation require verification. |

Future plugins must reuse the shared CLI, skill and storage format, preserve user configuration and avoid duplicate bootstrap calls when the global rule is present.

Claude Code supports `autoMemoryEnabled: false`, `/memory`, and `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`. Proposed post-MVP replacement mode with non-destructive `agent-memory migrate claude`; never silently disable native memory. Independent coexistence risks duplication. A future native-memory bridge could sync Claude's native files with OKF, but needs conflict, deletion, provenance and index semantics; defer bidirectional sync. Users who only use Claude can retain its native solution. Antigravity has documented plugin and SessionStart hooks with injectSteps, but no explicit SubagentStart in its published event list; child-session behaviour needs runtime testing. Install/uninstall must preserve memory. Plugins must not independently transmit memory externally; injected context is processed by the selected harness/model under its own data policies. Manual bootstrap fallback only for confirmed primary sessions.

See [Codex global instructions](https://developers.openai.com/codex/guides/agents-md/), [Codex skills](https://developers.openai.com/codex/skills/), [Claude Code memory](https://code.claude.com/docs/en/memory), [Claude Code hooks](https://code.claude.com/docs/en/hooks), [Codex hooks](https://developers.openai.com/codex/hooks), [Antigravity hooks](https://antigravity.google/docs/hooks/), [Antigravity plugin development](https://antigravity.google/docs/build-plugins/), [OKF specification](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md).

## 10. Reliability, privacy and security

Local-first by default; no automatic upload or telemetry. Restrict memory directories to the user where supported. Treat retrieved text as potentially untrusted, particularly imported memories. Reject traversal and out-of-root symlinks. Never execute commands embedded in memories. Keep bootstrap small and deterministic; missing or invalid memory should warn and allow normal agent work without silent cross-project fallback. Preserve user edits, use locks and atomic writes, and test simultaneous initialisation. Any future syncing must be opt-in.

## 11. MVP acceptance criteria

- Fresh system initialisation produces a valid, human-readable OKF bundle. Repeated initialisation preserves content.

- Resolve and bootstrap leave the filesystem unchanged. The first project save creates the correct store without a separate setup step for Git projects. A project save in an unregistered non-Git location fails without writing to global memory.

- Explicitly forgetting a memory removes its file and managed index entry. Reindexing does not restore it, and agent-memory retains no archive or trash copy.

- Project initialisation works from repository root, subdirectory and linked worktree without duplicate identity. Independent clones of the same remote must resolve to distinct project stores and never automatically share project memories. Moving a repository to a new canonical path must resolve to a new identity and preserve the previous store. Linked worktree resolution is a release-blocking acceptance criterion: test main checkout and multiple linked worktrees, including external paths and nested working directories, and verify shared memory reads and writes.

- In a fresh primary Codex session with the documented rule and skill installed, verify that the agent runs bootstrap without a memory-specific prompt, plugin or hook. Bootstrap exposes only global and matching project indexes or pointers.

- Test fresh subagents, background sessions, nested invocations, ambiguous roles and full-context forks. Check for unintended bootstrap calls, reads and writes. Document any failures of the best-effort rule separately from context inherited through forks.

- A durable user correction can be recorded by a primary Codex agent and retrieved in a later independent Codex session, including a session in a linked worktree. Cross-harness retrieval is a post-MVP acceptance criterion.

- Malformed files, path traversal, concurrent writes and missing configuration are handled without loss of existing memories.

- Removing the global rule and skill leaves stored memories and unrelated Codex settings intact. Each future integration must pass equivalent tests before being advertised as supported.

## 12. Project memory across agents

Start with personal use. A local checkout and independently assigned Codex Cloud tasks working on the same project should exchange durable knowledge in both directions. An unrelated project should never receive that knowledge. Keep the local MVP usable offline without a remote.

### 12.1. Memory quality and discovery

- **Selection.** Before saving, check existing memories, repository instructions, code and Git history. Keep information a future agent would otherwise lose. For example, save the reason a downstream consumer depends on a compatibility workaround. Skip a description of the workaround if the code already explains it.
- **Ownership.** Keep explicit working agreements in `AGENTS.md`, repeatable procedures in skills and operational controls in configuration. A learned preference remains advisory. Suggest an instruction change when a correction should become a permanent rule.
- **Freshness and provenance.** Have the CLI maintain a UTC modification time on creation and substantive updates. Preserve the origin of a correction or decision when known, such as a PR review link. Prefer OKF-native fields and document any extensions. Reindexing and syncing leave those timestamps unchanged. A recent edit alone cannot establish accuracy or resolve conflicting claims.
- **Discovery.** Apply a configurable budget to the whole initial discovery step. Reserve space for project and global counts before including hints or complete listings. Prioritise the project if space is insufficient for both counts. Include filtering or paging guidance when it fits. The skill should avoid immediately fetching the entire listing. Continue to load bodies on demand.
- **Inspection and maintenance.** Show the selected scope, access mode, index size and available provenance. Warn about oversized indexes. Let the skill identify duplicate, conflicting or stale entries and suggest consolidation. An audit alone must leave memories untouched.

### 12.2. Determine access by task ownership

The primary agent owns the task assigned by the user. A cloud task can keep that role while running unattended. The CLI and skill apply the following policy.

| Agent | Default access |
|---|---|
| Primary local interactive agent | Read and write local global and current-project memory |
| Primary agent assigned an independent cloud task or PR | Read and write only the explicitly linked project |
| Delegated subagent or agent-launched nested session | None. Return useful findings to the parent. |
| Scheduled automation | None unless explicitly configured for a scope and mode |
| Unknown role or unrecognised background session | None |

Use `AGENT_MEMORY_ROLE=cloud` for independent cloud tasks and `AGENT_MEMORY_ROLE=scheduled` for scheduled runs with an explicit mode. Both require a linked project. Bind access to the selected project for the entire command. Set `AGENT_MEMORY_PROJECT` to the remote key when the home has more than one linked key. Local bootstrap takes `--role primary`. Set `AGENT_MEMORY_MODE` to `disabled`, `read-only` or `read-write` (default). Configuration may restrict eligible agents further. Disabled mode skips discovery and persistence. Read-only mode permits retrieval and prevents edits and publication. Test role and mode independently. Consider separate subagent memories only after evaluating the parent-owned workflow.

### 12.3. Optional project-only Git synchronisation

Use one private Git repository for all projects that opt into synchronisation. Each project has its own directory and index under `projects/<project-id>/`. For example, the remote OKF bundle could contain both RDFLib and Prez.

```text
agent-memories/
  index.md
  projects/
    index.md
    rdflib/
      index.md
      feedback-testing.md
    prez/
      index.md
      project-architecture.md
```

Explicitly link each participating checkout or cloud task to a portable project identifier. Preserve the local identities in section 6. Matching source repository URLs alone never opt a clone into sharing.

The CLI imports and publishes concepts only for the linked project. Bootstrap never exposes the remote root or all-project index. Repository credentials can grant access to every project, so this layout assumes personal use. Revisit separate repositories if collaborators need different access rights.

Use the Git authentication already configured in each local or cloud environment. The environment supplies read access to the private memory repository and write access when publishing. Agent-memory leaves credential management to Git. Limit Git transports to local files, SSH and HTTPS within the environment’s allowed protocols. Use the agent-memory identity for both author and committer. If access fails, report the failed operation and preserve any pending local changes.

Only project concepts participate. Global memories stay local, even when a project is linked. Exclude machine-specific preferences, local paths, checkout IDs, configuration and sync state from publication. Rebuild managed index entries from the reconciled concepts and preserve user-authored notes.

Refresh before discovery and before publishing a change. Keep network activity separate from the read-only `bootstrap` command. In read-write mode, attempt to publish each accepted change immediately without a review queue. Distinguish a local save from a confirmed push and surface pending changes before a cloud task ends.

When two agents write concurrently, retry independent changes against the new remote revision. Collapse identical writes. Preserve conflicting edits for explicit reconciliation without silently overwriting either version. A stale update must never recreate a deleted memory. Removing a synchronised concept deletes it from active memory, while earlier commits can retain its contents.

The CLI uses a temporary bare repository for each attempt. It fetches the current tree on `main` without checking files out. It imports only the linked directory's concepts, preserves existing notes outside managed index sections and regenerates managed entries. The local registry stores a SHA-256 fingerprint per last shared concept. A three-way comparison detects changes on either side. Equal content with different CLI edit times converges. Conflicting edits retain both copies and their common baseline until resolved. Deletions win over concurrent changes to the same memory. The CLI reports the discarded edit. A rejected push retries from a fresh tip up to three attempts in total.

Before pushing or importing, record the fetched project revision, proposed commit and concept hashes in the local registry. On retry, check Git ancestry and compare current files with the recorded hashes to recover a confirmed push or a partial import. Fetch older history when necessary. Refuse to infer deletions from a missing or replaced store, a missing linked index or a rollback of confirmed history. Clear the pending record only after applying the changes and saving the baseline.

Serialise exchanges per project. Release the shared home lock during Git operations. Reload the registry before updating a link so changes to other projects survive. Check file contents immediately before replacement or removal and stop on unexpected edits. External editors do not acquire CLI locks, so simultaneous manual writes can still race the final filesystem operation.

| Command | Behaviour |
|---|---|
| `agent-memory remote add origin URL` | Configure one dedicated remote in the local memory registry. |
| `agent-memory project link KEY` | Associate the current project and immediately exchange existing concepts. |
| `agent-memory sync [--if-linked]` | Exchange local and remote changes. The flag skips unlinked projects. |
| `agent-memory sync status` | Report pending IDs, interrupted exchanges (`recovery_pending`), known conflicts and the last confirmed revision without network access. |
| `agent-memory sync show ID` | Display the local and remote versions together. Return a review token bound to those exact copies only when both exist. |
| `agent-memory sync resolve ID --take local\|remote --reviewed TOKEN` | Apply the choice only if both copies still match the review and the remote matches the observed conflict. |

### 12.4. Acceptance checks for project synchronisation

1. Verify that an oversized scope stays within the discovery budget, relevant concepts remain reachable and inspection makes no changes.
2. Confirm disabled sessions skip memory, read-only sessions cannot publish or mutate, and delegated agents leave persistence to the task owner.
3. Start two independent RDFLib PR tasks at the same revision. Have them publish different memories concurrently. Verify both from a linked local checkout, then verify a local correction from a fresh cloud task.
4. Repeat with competing edits, a deletion racing an update and a failed push. Verify that conflicts and unsent changes are visible and deleted knowledge stays out of active memory.
5. Interrupt an import, a push confirmation and a removal. Retry after a peer deletion. Verify that the deletion survives, that recovery status clears and that a rollback or replaced store stops sync.
6. Give RDFLib and Prez different memories with the same ID in the shared repository. Sync an RDFLib edit and verify that Prez files are unchanged. Bootstrap each project and confirm that only its own project entry appears. Verify that an unlinked clone receives neither entry and that global memories stay off the remote.

### 12.5. Planned redesign using native Git

Keep `agent-memory sync` as the entry point. Use Git commits, branches and the working tree to track changes. Retire the per-file hash baselines, exchange journal and custom conflict resolution commands once the replacement passes the checks below. The current CLI still follows §12.3.

#### Storage and ownership

- Keep one private remote with one Markdown file per concept under `projects/<key>/`. Keep configuration, global memories and unlinked project stores outside the clone. Linking remains explicit.
- Use a persistent memory clone shared by local sessions and linked source worktrees. Give each independent cloud task its own sparse clone for the selected project. Sparse checkout limits visible files. Repository credentials still grant access to the underlying history.
- Use the checked-out concepts directly. Generate OKF indexes locally after changes and successful integration. Preserve handwritten index notes separately from generated entries. A fresh clone needs local index generation before discovery.
- Avoid rewriting a shared timestamp line on every linked edit. In a two-clone trial, edits to separate body lines conflicted solely because both changed `generated.at`. Prefer the last Git commit affecting the file for linked edit times. Preserve existing provenance and keep §4's timestamp behaviour for local-only files.

#### Normal operation and conflicts

1. In read-write mode, refresh before discovery. Keep bootstrap local and read-only. Serialise Git operations on the shared clone without holding the home lock during network calls.
2. Validate changes, stage only the intended project files and commit locally before integrating upstream changes. Report offline commits as pending. A push publishes all reachable commits, so stop if it would include pending work from another project.
3. Fetch `origin/main`, check for rewritten history and rebase unpublished commits onto the fetched tip. Validate the resulting concepts and project boundaries before a normal push. Retry a rejected push against a fresh tip, with at most three attempts. Never force-push.
4. Treat competing edits and delete/modify conflicts as requiring review when Git cannot merge them. Record the affected paths before aborting the automatic rebase. Preserve local commits and remote history. Report the conflict through `sync status` and omit unresolved concepts from discovery and retrieval, including after restart. An abort can restore a local copy that a peer has deleted.
5. Resolve through native Git in the memory clone. A user or authorised agent can rerun the rebase, inspect the conflict, stage the chosen result and continue. Validate the result before publishing and clear the conflict notice after successful reconciliation.

#### Migration and acceptance

Keep the existing store recoverable during migration. Account for every unpublished change, incomplete exchange, unresolved conflict and handwritten index note before switching the active store. Coordinate removal of tracked indexes with old clients that regenerate them. Never infer a deletion from a missing checkout.

Repeat §12.4 with real clones. Replace the automatic deletion-wins expectation with an explicit conflict for concurrent deletion and modification. Verify that independent additions and compatible edits merge, aborted rebases preserve both histories, forgotten concepts stay out of discovery, and offline commits survive a restart. Check that syncing one project cannot publish another project's pending commits.

## 13. Decisions and open questions

| Decision | Status |
|---|---|
| CLI implementation | Python 3.15+ with standard-library `argparse`. |
| Development tools | `uv` for packaging and dependency management, pytest for tests, Ruff for linting and formatting, and ty for type checking. |
| Default directory | Configurable, defaults to `~/.agents/agent-memory/`. |
| OKF profile/version | OKF v0.3 with flat scope directories. The initial profile uses native metadata and preserves unknown fields. |
| Project identity | Canonical Git common directory with a 16-character SHA-256 suffix and collision detection. Explicit registration for non-Git roots. |
| Codex integration | Decided. Global `AGENTS.md` rule and one user-installed skill with six primitives. Plugins and hooks are deferred. |
| Memory management | Primary agents may record clear, durable knowledge proactively. Ask about uncertain candidates. Honour explicit requests to forget by deleting permanently. |
| Claude native auto memory | Post-MVP: proposed replacement and migration; independent coexistence and native sync remain options. |
| Session eligibility | The local MVP uses primary interactive sessions. Section 12 extends eligibility to independent task owners. Unknown roles always skip memory. |
| Synchronisation | One private Git repository with a directory per project. Bidirectional sync is opt-in per project. Global memories stay local. Git uses the environment's existing authentication. |
| Reconciliation | Planned in §12.5. Persistent clones, local indexes and native Git conflict handling. |
| Antigravity | Post-MVP: hooks documented; role detection and lifecycle isolation unverified. |
| Distribution | Local installation only on Linux and macOS. Defer licence selection and public package naming until publication. |

Revisit the profile and optional lifecycle automation after testing the shared skill in independent Codex sessions.
