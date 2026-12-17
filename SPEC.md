# agent-memory — Technical specification

**Status:** Draft v0.20 · 18 December 2026

A portable, local-first, project-only memory system for coding agents. The CLI and Markdown store work independently of any agent runtime.

Sections 1–11 cover the local core. Section 12 covers task ownership, opt-in synchronisation and native Git reconciliation. The [integration guides](docs/integrations/README.md) document setup and verification for individual harnesses.

## 1. Goals and scope

- Use Open Knowledge Format (OKF) as the canonical storage format.

- Provide one shared agent skill for discovering, retrieving, recording and maintaining durable memories.

- Provide a deterministic CLI for system initialisation and project-memory provisioning.

- Let independent clients share a store through the same CLI, project identity rules and file format. A change of harness alone must never require migration or create a different project identity.

- Ask primary interactive agents to discover relevant memories at startup. Leave memory retrieval and maintenance to the parent when it delegates work.

- Keep memory human-readable, inspectable and portable across harnesses.

The MVP excludes harness plugins, lifecycle hooks, native memory migration, vector databases, hosted services, mandatory embeddings, automatic cross-device sync and additional model calls on every turn.

## 2. Architecture

The CLI is the interface shared by human users, scripts and agents.

1. The Python CLI manages local OKF bundles, resolves project identity, validates files and emits bounded bootstrap output. Local operations require no model or network access. Linked projects use Git for synchronisation.
2. The shared `agent-memory` skill guides the agent's decisions about what to remember, retrieve, update or forget. It uses the CLI for deterministic operations.
3. Optional integrations tell eligible agents when to use the skill or invoke the CLI. They supply the working directory, task role and access mode. Integration instructions contain no memory content.

The core must work without any installed harness. It must never locate or modify an agent’s settings, instructions or installed skills. A user can inspect or edit memories with a text editor.

## 3. Storage and scoping

```text
~/.agents/agent-memory/
  config.json
  memory/
    index.md
    projects/
      index.md
      rdflib-a83f2c91d43e6b70/
        index.md
        feedback-cleanup-after-merge.md
        project-v8-release.md
        reference-ci-workflows.md
```

The storage root defaults to `~/.agents/agent-memory/` and is configurable. The MVP targets [OKF v0.3](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md). Root metadata declares the OKF version. Subdirectory indexes use relative Markdown links; concept files carry a non-empty type. Reserved index.md and log.md files are not memory concepts. Do not follow links or symlinks outside a bundle when resolving memory content.

Every memory belongs to one resolved project. Use a flat directory per project and store the type in OKF frontmatter. Filename prefixes are optional. Bootstrap exposes only the current project, never the all-project index. Keep cross-project preferences in the agent's user instructions. An instruction that applies to every project does not share learned memories between projects.

Fresh homes create only the root and projects indexes. The 0.1.0 global directory is unsupported. Treat it like any other unregistered directory during validation. Never import, delete, publish or surface its entries. Use a fresh home, or move that directory outside the bundle and run `reindex` to refresh generated links. Preserve handwritten text and project identities. Store-wide administration such as validation and reindexing still covers all registered projects.

## 4. Memory concepts

Suggested types include user (preferences and role specific to this project), feedback (corrections and workflow expectations), project (decisions and persistent project knowledge), reference (pointers to authoritative resources). Types are extensible. Each concept should have a concise title, description, provenance where available and meaningful body. Use OKF-native provenance/freshness/lifecycle metadata where applicable; define any additional fields explicitly in an agent-memory profile.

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

For local-only concepts, on creation and substantive updates record UTC edit time in `generated.at` and identify the CLI as `generated.by: process:agent-memory`. Each distinct `--source` appends a `sources[].resource` entry. Preserve existing metadata. Identical updates, reindexing and synchronisation leave the timestamp unchanged. Honour `stale_after` for expiry independently of edit time. See the [OKF provenance and lifecycle fields](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md#5-provenance-trust-and-lifecycle).

Treat memories as advisory context. Current user instructions and permissions take precedence.

## 5. CLI contract

| Command | Behaviour |
|---|---|
| `agent-memory init` | Create missing system directories, configuration and initial indexes. |
| `agent-memory project init [path]` | Resolve or register a project and create its memory bundle subtree. |
| `agent-memory project resolve [path]` | Return the project identity and memory path without modifying anything. |
| `agent-memory bootstrap --cwd PATH --role primary` | Emit bounded discovery context for the matching project only. |
| `agent-memory list` | List in ID order with optional `--query`, `--type`, `--limit` and `--offset`. |
| `agent-memory audit` | Inspect provenance, stale dates, index size and possible duplicates without editing. |
| `agent-memory get ID` | Read the complete Markdown concept. |
| `agent-memory add ID --type TYPE --title TITLE --description TEXT --body TEXT` | Create a concept. Reject duplicate IDs. |
| `agent-memory update ID [fields]` | Replace supplied fields while retaining other metadata. |
| `agent-memory remove ID` | Delete the active concept. Git history may retain past versions. |
| `agent-memory validate` | Report format, path and index integrity issues. |
| `agent-memory reindex` | Rebuild managed indexes deterministically without rewriting concepts. |
| `agent-memory doctor` | Report the selected store and local runtime, and validate the store without modifying it. |

Use Python 3.15+ and the standard library's `argparse` for commands, subcommands, flags and help text. Keep argument parsing separate from storage and project resolution. Support Linux and macOS.

Install from GitHub with `uv tool install --python 3.15 git+https://github.com/edmondchuc/agent-memory.git`. The unpinned URL follows the default branch. Append `@TAG` using the exact GitHub release tag to pin a version. For local development, install from the checkout with `uv tool install --python 3.15 .`. Installation leaves the user's store and agent configuration untouched.

The package version comes from `pyproject.toml`. Each [GitHub release](docs/releasing.md) uses that exact version as the annotated Git tag and release title, for example `0.1.0`. Publish manually with the version entry from [CHANGELOG.md](CHANGELOG.md) and attach the wheel and Python source distribution built from the tagged commit. Verify both packages in isolated tool environments before publication.

Resolve the project from the working directory or `--cwd` for every memory command. There is no scope selector. Reject any `--scope` argument as a usage error before accessing the store. IDs are 1–120 lowercase ASCII letters, digits, hyphens or underscores, starting with a letter or digit. Omit the file extension. The IDs `index` and `log` are reserved. Use `--body -` for stdin. The memory profile requires a non-empty type, title, description and body.

`--home` overrides `AGENT_MEMORY_HOME`, which overrides the default location. `--cwd` selects a working directory. Commands accept `--json`. Exit codes are 0 for success, 1 for operational errors and 2 for usage errors. Bootstrap returns success with a warning for unavailable memory and returns no memories. The JSON result is either an object with a single `project` key or `{}`. It emits no memories unless the caller declares an eligible task role. Bootstrap budgets the JSON output at 4,096 UTF-8 bytes by default. Use `--budget` or `AGENT_MEMORY_BUDGET` to change it. Oversized listings fall back to counts and paging hints as space allows.

`doctor --json` returns `home`, `python`, `git`, `mode` and `errors`. Git is the executable path or `null` when unavailable. A valid local store can pass without Git. Missing or invalid stores produce diagnostics and a nonzero exit code. Integration-specific checks belong in the relevant guide.

Initialisation must be idempotent and preserve existing memories. Reads, including resolution and bootstrap, must never create files or directories. Run `agent-memory init` once per memory home. The first save in a Git checkout creates its project store if needed. Non-Git projects require explicit registration first. An unresolved project write must fail before changing the store.

Removal deletes the requested local concept and its managed index entry. The CLI keeps no trash copy. See section 12 for Git history. Provide meaningful exit codes, stderr diagnostics and optional JSON. Use deterministic ordering, atomic writes, locking and a proper YAML parser. The CLI must never invoke a model.

## 6. Project identity

Project memory belongs to a checkout and its linked Git worktrees. Independent clones have different identities even when they share a remote URL.

For Git projects, run `git rev-parse --path-format=absolute --git-common-dir` from the requested working directory. Canonicalise the returned path and hash it with SHA-256. Combine a readable label derived from the common directory with the first 16 hexadecimal characters of the digest. Check for collisions before sharing a store. The repository root, subdirectories, branches and all linked worktrees must resolve identically.

If a Git worktree is detected but its identity cannot be resolved, skip project memory and report the problem. Never register that worktree as a separate non-Git project. Non-Git projects require no Git installation. Register a canonical root explicitly with `agent-memory project init [path]`. For descendants, the nearest registered ancestor wins. Stop both Git and directory discovery before crossing into a parent listed in `GIT_CEILING_DIRECTORIES`. Outside any registered project, bootstrap returns no memories and other memory commands fail. A Git checkout with no saved memories may return an empty listing.

The `projects` mapping in `config.json` records each ID with its kind (`git` or `directory`) and canonical absolute root. Record the device and inode of the root and check both on reuse. For a linked store, also check the device and inode of the local memory directory and require its managed index. A legacy record missing this metadata needs explicit confirmation with `project init` in the original checkout. Resolve symlinks before hashing the filesystem bytes of the path. The CLI rejects an existing store without a matching registry entry. For non-Git projects the registered directory itself supplies the label and hash input.

Moving a repository to a different canonical path creates a new identity. Preserve the old store without automatically migrating, merging, deleting or reassociating its memories. Write no identity metadata into the repository. Manual relocation or aliases may be considered after the MVP.

## 7. Shared skill

- Initialise and retrieve. Use the CLI for explicit setup. During discovery, consult the current project index and read relevant concepts on demand without provisioning a store.

- Add, update and remove: identify durable knowledge, check duplicates, preserve provenance and call deterministic CLI mutation primitives.

- Suggest: proactively identify candidates; ask before saving ambiguous, sensitive or potentially temporary information. The primary agent may record clear, durable project decisions and corrections without asking first.

One `agent-memory` skill covers all six primitives (initialise, retrieve, add, update, remove, suggest). The agent decides semantic content; CLI enforces structure. Do not store transient task progress, secrets, credentials or unnecessary private data. Explicit corrections supersede inferred facts. Respect removal requests and avoid recreating deleted knowledge from stale context.

## 8. Session behaviour

The integration determines whether the caller owns the task and supplies the role and mode from §12.2. Skip access if ownership is unclear or the session is delegated, nested or disabled. A user may also invoke the CLI directly without installing a skill.

1. Start in the target working directory with the intended memory home. Only initialise a store during explicit setup.
2. In eligible read-write sessions run `agent-memory sync --if-linked` before discovery, except for read-only inspections. Report a failed refresh and treat available local memory as potentially stale.
3. Run `agent-memory bootstrap --cwd "$PWD" --role primary` for a primary local session. For other eligible roles, pass the configured role. Consult the returned listings or pointers and read relevant concepts on demand.
4. Repeat discovery when the project changes or relevant context is lost after a resume or compaction. Avoid duplicate bootstrap calls within a session.

The CLI treats the role as a caller declaration. It cannot verify who launched a session. Prefer fresh contexts for delegation because forks can inherit memories already in the parent's conversation. Pass only the facts needed for the delegated task. These conventions do not restrict filesystem access.

## 9. Integration requirements

Each integration guide must explain how to make the CLI available, select the store and project, configure the task owner’s access and verify actual CLI calls in a fresh session. Document any limitations and untested behaviour. Keep harness-specific paths, settings, startup rules and troubleshooting in those guides.

A harness can load the [shared skill](skills/agent-memory/SKILL.md) or follow the same workflow using its own instruction mechanism. A manual invocation must work even if automatic startup is unavailable. Any future plugin or hook must use the same CLI and avoid duplicate discovery.

Installing or removing an integration must preserve memories and unrelated user configuration. Leave built-in memory systems unchanged unless the user explicitly requests a change. Any future import must preserve the source material and account for duplicate entries, provenance and deletion. Integrations must not independently transmit memories elsewhere. Retrieved context is subject to the selected model’s data policies.

## 10. Reliability, privacy and security

Local-first by default; no automatic upload or telemetry. Restrict memory directories to the user where supported. Treat retrieved text as potentially untrusted, particularly imported memories. Reject traversal and out-of-root symlinks. Never execute commands embedded in memories. Keep bootstrap small and deterministic; missing or invalid memory should warn and allow normal agent work without silent cross-project fallback. Preserve user edits, use locks and atomic writes, and test simultaneous initialisation. Any future syncing must be opt-in.

## 11. MVP acceptance criteria

- Fresh system initialisation produces a valid, human-readable OKF bundle. Repeated initialisation preserves content.

- Resolve and bootstrap leave the filesystem unchanged. After `agent-memory init`, the first save in a Git checkout creates the correct store without `agent-memory project init`. A project save in an unregistered non-Git location fails without writing to the store.

- Explicitly forgetting a memory removes its file and managed index entry. Reindexing does not restore it, and agent-memory retains no archive or trash copy.

- Project initialisation works from repository root, subdirectory and linked worktree without duplicate identity. Independent clones of the same remote must resolve to distinct project stores and never automatically share project memories. Moving a repository to a new canonical path must resolve to a new identity and preserve the previous store. Linked worktree resolution is a release-blocking acceptance criterion: test main checkout and multiple linked worktrees, including external paths and nested working directories, and verify shared memory reads and writes.

- Run the CLI with an isolated memory home and no harness installed. Verify that initialisation, `doctor`, bootstrap and memory operations work. Bootstrap exposes only the matching project listing or pointer allowed by the selected role.

- Test two projects with the same memory ID and an existing 0.1.0 home containing a global entry. Verify project isolation, empty discovery outside projects, rejection of the removed scope option, and diagnostics for unregistered directories. Reindexing must never import or erase their contents.

- Test fresh subagents, background sessions, nested invocations, ambiguous roles and full-context forks. Check for unintended bootstrap calls, reads and writes. Document any failures of the best-effort rule separately from context inherited through forks.

- Record a durable correction in one client and retrieve it in an independent client using the same store from a linked worktree. Verify that changing the caller leaves the project identity unchanged. Test retrieval across two different harnesses before advertising that pairing as verified.

- Malformed files, path traversal, concurrent writes and missing configuration are handled without loss of existing memories.

- For each integration that advertises automatic discovery, verify that a fresh task owner runs bootstrap without a memory-specific prompt. Removing the integration must leave stored memories and unrelated settings intact. Record integration test results separately from core test results.

## 12. Project memory across agents

Start with personal use. A local checkout and independently assigned cloud tasks working on the same project should exchange durable knowledge in both directions. An unrelated project should never receive that knowledge. Keep the local MVP usable offline without a remote.

### 12.1. Memory quality and discovery

- **Selection.** Before saving, check existing memories, repository instructions, code and Git history. Keep information a future agent would otherwise lose. For example, save the reason a downstream consumer depends on a compatibility workaround. Skip a description of the workaround if the code already explains it.
- **Ownership.** Keep explicit working agreements in project instructions, repeatable procedures in skills and operational controls in configuration. A learned preference remains advisory. Suggest an instruction change when a correction should become a permanent rule.
- **Freshness and provenance.** Use UTC modification times for local-only edits and the latest Git commit affecting a linked file for its audit time. Preserve the origin of a correction or decision when known, such as a PR review link. Prefer OKF-native fields and document any extensions. Reindexing leaves edit times unchanged. A rebase can change Git commit times. A recent edit alone cannot establish accuracy or resolve conflicting claims.
- **Discovery.** Apply a configurable budget to the whole initial discovery step. Return the full project listing if it fits, omitting the optional index path first. Otherwise prioritise the project count. Include filtering or paging guidance when it fits, preserving the selected working directory and memory home. The skill should avoid immediately fetching the entire listing. Continue to load bodies on demand.
- **Inspection and maintenance.** Show the access mode, index size and available provenance. Omit the old audit scope field. Warn about oversized indexes. Let the skill identify duplicate, conflicting or stale entries and suggest consolidation. An audit alone must leave memories untouched.

### 12.2. Determine access by task ownership

The primary agent owns the task assigned by the user. A cloud task can keep that role while running unattended. The CLI and skill apply the following policy.

| Agent | Default access |
|---|---|
| Primary local interactive agent | Read and write only the current project |
| Primary agent assigned an independent cloud task or PR | Read and write only the explicitly linked project |
| Delegated subagent or agent-launched nested session | None. Return useful findings to the parent. |
| Scheduled automation | None unless explicitly configured for a linked project and mode |
| Unknown role or unrecognised background session | None |

Use `AGENT_MEMORY_ROLE=cloud` for independent cloud tasks and `AGENT_MEMORY_ROLE=scheduled` for scheduled runs with an explicit mode. Both require a linked project. Bind access to the selected project for the entire command. Set `AGENT_MEMORY_PROJECT` to the remote key when the home has more than one linked key. Local bootstrap takes `--role primary`. Set `AGENT_MEMORY_MODE` to `disabled`, `read-only` or `read-write` (default). Configuration may restrict eligible agents further. Disabled mode skips discovery and persistence. Read-only mode permits retrieval and prevents edits and publication. Test role and mode independently. Consider separate subagent memories only after evaluating the parent-owned workflow.

### 12.3. Optional project-only Git synchronisation

Use one private Git repository for all projects that opt into synchronisation. Store one Markdown file per concept under `projects/<key>/`. The repository might contain `projects/rdflib/testing.md` and `projects/prez/architecture.md`. Generate the OKF indexes in each local bundle.

Explicitly link each participating checkout or cloud task to a portable project identifier. Preserve the local identities in section 6. Matching source repository URLs alone never opt a clone into sharing.

The CLI imports and publishes concepts only for the linked project. Bootstrap never exposes the remote root or all-project index. Repository credentials can grant access to every project, so this layout assumes personal use. Revisit separate repositories if collaborators need different access rights.

Use the Git authentication already configured in each local or cloud environment. The environment supplies read access to the private memory repository and write access when publishing. Agent-memory leaves credential management to Git. Limit Git transports to local files, SSH and HTTPS within the environment’s allowed protocols. Use the agent-memory identity for both author and committer. If access fails, report the failed operation and preserve any pending local changes.

Only concepts from the linked project participate. Exclude machine-specific preferences, local paths, checkout IDs, configuration and sync state from publication. Rebuild managed index entries from the reconciled concepts and preserve user-authored notes.

Refresh before discovery and before publishing a change. Keep network activity separate from the read-only `bootstrap` command. In read-write mode, attempt to publish each accepted change immediately without a review queue. Distinguish a local save from a confirmed push and surface pending changes before a cloud task ends.

When two agents write concurrently, retry independent changes against the new remote revision. Collapse identical writes. Preserve conflicting edits for explicit reconciliation without silently overwriting either version. A stale update must never recreate a deleted memory. Removing a synchronised concept deletes it from active memory, while earlier commits can retain its contents.

| Command | Behaviour |
|---|---|
| `agent-memory remote add origin URL` | Configure one dedicated remote in the local memory registry. |
| `agent-memory remote migrate` | Explicit administrative upgrade of tracked indexes across the remote. Stop older clients before running it. |
| `agent-memory project link KEY` | Associate the current project and immediately exchange existing concepts. |
| `agent-memory sync [--if-linked]` | Exchange local and remote changes. The flag skips unlinked projects. |
| `agent-memory sync status` | Report the memory checkout, pending IDs, conflicts, recovery state and last known upstream revision without network access. |

### 12.4. Acceptance checks for project synchronisation

1. Verify that an oversized project index stays within the discovery budget, relevant concepts remain reachable and inspection makes no changes.
2. Confirm disabled sessions skip memory, read-only sessions cannot publish or mutate, and delegated agents leave persistence to the task owner.
3. Start two independent RDFLib PR tasks at the same revision. Have them publish different memories concurrently. Verify both from a linked local checkout, then verify a local correction from a fresh cloud task.
4. Repeat with competing edits, a deletion racing an update and a failed push. Verify that conflicts and unsent changes are visible and deleted knowledge stays out of active memory.
5. Interrupt an import, a push confirmation and a removal. Retry after a peer deletion. Verify that the deletion survives, that recovery status clears and that a rollback or replaced store stops sync.
6. Give RDFLib and Prez different memories with the same ID in the shared repository. Sync an RDFLib edit and verify that Prez files are unchanged. Bootstrap each project and confirm that only its own project entry appears. Verify that an unlinked clone receives neither entry and that legacy files from outside the project stay off the remote.

### 12.5. Native Git reconciliation

Keep `agent-memory sync` as the entry point. Use Git commits, branches and the working tree to track changes. Only legacy migration reads per-file baselines. Git handles conflict resolution.

#### Storage and ownership

- Keep one private remote with one Markdown file per concept under `projects/<key>/`. Keep configuration, retired files and unlinked project stores outside the clone. Linking remains explicit.
- Use one persistent sparse memory clone per linked checkout at `memory/projects/<local-id>.clone/`. Local sessions and linked source worktrees share it. Separate clones keep offline commits for different projects on independent branches. Give each independent cloud task its own sparse clone for the selected project. Sparse checkout limits visible files. Repository credentials still grant access to the underlying history.
- Use the checked-out concepts directly. Generate OKF indexes locally after changes and successful integration. Preserve handwritten index notes separately from generated entries. A fresh clone needs local index generation before discovery.
- Avoid rewriting a shared timestamp line on every linked edit. In a two-clone trial, edits to separate body lines conflicted solely because both changed `generated.at`. Use the last Git commit affecting the file for linked edit times. Preserve existing provenance and keep §4's timestamp behaviour for local-only files.

#### Normal operation and conflicts

1. In read-write mode, refresh before discovery. Keep bootstrap local and read-only. Serialise Git operations on the shared clone without holding the home lock during network calls.
2. Validate changes, stage only the intended project files and commit locally before integrating upstream changes. Report offline commits as pending. A push publishes all reachable commits, so stop if it would include pending work from another project.
3. Fetch `origin/main`, check for rewritten history and rebase unpublished commits onto the fetched tip. Validate the resulting concepts and project boundaries before a normal push. Retry a rejected push against a fresh tip, with at most three attempts. Never force-push.
4. Treat competing edits and delete/modify conflicts as requiring review when Git cannot merge them. Record the affected paths before aborting the automatic rebase. Preserve local commits and remote history. Report the conflict through `sync status` and omit unresolved concepts from discovery and retrieval, including after restart. An abort can restore a local copy that a peer has deleted.
5. Resolve through native Git in the memory clone. A user or authorised agent can rerun the rebase, inspect the conflict, stage the chosen result and continue. Validate the result before publishing and clear the conflict notice after successful reconciliation.

#### Migration and acceptance

Keep the existing store recoverable during migration. Account for every unpublished change, incomplete exchange, unresolved conflict and handwritten index note before switching the active store. Stop old clients before `remote migrate` moves handwritten material to `notes/` and removes tracked indexes. Repeat `project link KEY` for each legacy store. Verify the old baseline against its commit, rebase unpublished edits and preserve the old directory. Refuse incomplete exchanges or unresolved legacy conflicts. Never infer a deletion from a missing checkout.

Repeat §12.4 with real clones. Require an explicit conflict for concurrent deletion and modification. Verify that independent additions and compatible edits merge, aborted rebases preserve both histories, forgotten concepts stay out of discovery, and offline commits survive a restart. Check that syncing one project cannot publish another project's pending commits.

## 13. Decisions and open questions

| Decision | Status |
|---|---|
| CLI implementation | Python 3.15+ with standard-library `argparse`. |
| Development tools | `uv` for packaging and dependency management, pytest for tests, Ruff for linting and formatting, and ty for type checking. |
| Default directory | Configurable, defaults to `~/.agents/agent-memory/`. |
| OKF profile/version | OKF v0.3 with flat project directories. The initial profile uses native metadata and preserves unknown fields. |
| Project identity | Canonical Git common directory with a 16-character SHA-256 suffix and collision detection. Explicit registration for non-Git roots. |
| Agent integrations | Optional. Share the CLI, storage format and skill. Document each integration independently. |
| Memory management | Primary agents may record durable project knowledge proactively. Ask about uncertain candidates. Honour explicit requests to forget by deleting permanently. |
| Session eligibility | The local MVP uses primary interactive sessions. Section 12 extends eligibility to independent task owners. Unknown roles always skip memory. |
| Synchronisation | One private Git repository with a directory per project. Bidirectional sync is opt-in per project. Git uses the environment's existing authentication. |
| Reconciliation | Implemented in §12.5. Persistent clones, local indexes and native Git conflict handling. |
| Distribution | MIT-licensed CLI distributed through GitHub Releases. The package and executable are both named `agent-memory`. |

Revisit the profile and optional lifecycle automation after testing the shared skill in independent sessions across multiple harnesses.
