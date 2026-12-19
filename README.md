# pit

[![CI](https://github.com/profess/pit/actions/workflows/ci.yml/badge.svg)](https://github.com/profess/pit/actions/workflows/ci.yml)

**Git-native prompt history for AI-assisted coding.** Run `pit init` once and every commit
automatically carries the prompts you gave your AI coding agent while making it.

`git log` tells you *what* changed. With AI agents writing more of the code, the most useful
context is often *what was asked for*, and that lives in a chat window that disappears.
pit saves those prompts next to the code they produced, in ordinary Git commits, with no
server, no wrapper command, and no extra step per prompt.

Supports **Claude Code** and **OpenAI Codex**.

```console
$ pit init --source claude
pit initialized in /home/me/client
prompt source: claude
hooks installed

# ...work with Claude Code as usual...

$ pit status
pit initialized
Repo: /home/me/client
Prompt source: claude
Uncaptured prompts: 2
Sessions directory: /home/me/client/.pit/sessions
Last captured prompt: none
Hooks: OK

$ git commit -am "Add retry with backoff to fetch_page"
$ git show --stat --format='%h %s' HEAD
471755e Add retry with backoff to fetch_page

 .gitignore                             |  1 +
 .pit/config.json                       |  7 +++++++
 .pit/sessions/2026-12-19_90847a8a.json | 23 +++++++++++++++++++++++
 client.py                              |  1 +
 4 files changed, 32 insertions(+)

$ pit show HEAD
Commit: 471755e Add retry with backoff to fetch_page

Prompts:

--- Prompt 1 ---
Add retry with exponential backoff to fetch_page()

--- Prompt 2 ---
Cap the backoff at 30s and add a test for it
```

## Install

Requires Python 3.11+ and Git. No runtime dependencies.

```sh
pipx install git+https://github.com/profess/pit.git
# or
pip install git+https://github.com/profess/pit.git
```

Then, inside any Git repository:

```sh
pit init --source claude   # Claude Code (~/.claude/projects)
pit init --source codex    # OpenAI Codex (~/.codex/sessions), also the default
```

## How it works

```mermaid
sequenceDiagram
    participant You
    participant Git
    participant Hook as pit pre-commit hook
    participant Agent as Claude Code / Codex transcripts
    You->>Git: git commit
    Git->>Hook: pre-commit
    Hook->>Agent: read prompts typed in this repo
    Hook->>Hook: keep only prompts newer than last capture
    Hook->>Git: write + stage .pit/sessions/<id>.json
    Git->>Git: create commit (code + session file)
    Git->>Hook: post-commit: mark prompts as captured
```

* **Capture happens in Git hooks.** `pit init` installs `pre-commit` and `post-commit` hooks
  inside a clearly marked block, so existing hooks are kept and re-running `init` is
  idempotent. The pre-commit hook reads the agent's local transcripts, selects the prompts
  since the last capture, writes them to `.pit/sessions/<session-id>.json`, and stages that
  file so it lands **in the same commit**. Capture is only confirmed once the commit
  succeeds. If the commit is aborted, the pending session is reused next time and prompts
  are neither lost nor duplicated.
* **Only this repo's prompts.** Transcripts are filtered by the working directory recorded
  in each session, so prompts from other projects never leak into this repo's history.
  For Claude Code, pit opens only the project folders that match the repository (or its
  subdirectories), then checks every entry's `cwd`. Tool results, sub-agent messages,
  injected skill and context text, and local-command output are excluded, so you get only what
  a person typed.
* **Plain files, plain Git.** Session files are named by session ID rather than commit SHA (the SHA
  doesn't exist yet at pre-commit time), so amends and rebases just work. `pit show <commit>`
  finds the session files a commit added or modified with `git diff-tree` and reads them
  with `git show <commit>:<path>`, so it works on any commit and any clone.
* `.pit/config.json` and `.pit/sessions/` are committed. `.pit/state.json` holds the local
  capture marker and is added to `.gitignore` automatically.

## Commands

| command | what it does |
|---|---|
| `pit init [--source claude\|codex]` | create `.pit/`, install hooks, ignore local state. With `--source` on an initialized repo, switch tools |
| `pit status` | configured source, number of prompts waiting to be attached, hook health |
| `pit doctor` | read-only checks for the Git repo, config, ignore rule, source path, and hooks, each with a suggested fix |
| `pit show <commit>` | print the prompts attached to a commit |
| `pit capture` | run the pre-commit capture manually (debugging) |
| `pit hook pre-commit` / `post-commit` | internal, called by the installed hooks |

## Session file format

```json
{
  "session_id": "2026-12-19_90847a8a",
  "captured_at": "2026-12-19T05:07:01Z",
  "tool": "claude",
  "source": { "type": "claude", "path": "~/.claude/projects" },
  "prompts": [
    { "id": "claude:s1:a", "timestamp": "2026-05-03T10:00:01Z",
      "text": "Add retry with exponential backoff to fetch_page()" }
  ]
}
```

This repository uses pit on itself: try `pit show 402795b` in a clone to see the 26
prompts behind the commit that implemented capture.

## Development

```sh
git clone https://github.com/profess/pit.git && cd pit
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
python -m pytest
```

The suite (28 tests) drives the real CLI against temporary Git repositories. It covers
hook installation that preserves existing hooks, capture on commit, aborted commits,
deduplication across commits, `pit show`, doctor diagnostics, and transcript parsing
for both Codex and Claude Code, including filtering out other repos. CI runs it on Linux and
macOS for Python 3.11-3.13.

`./pit` at the repo root runs the CLI straight from `src/` without installing.
`docs/` has a module-by-module walkthrough. `AGENTS.md` and `PLAN.md` hold the original
product spec and implementation plan.

## Roadmap

* More sources (Cursor, Aider) behind the same `PromptSource` interface
* Optional secret redaction before prompts are committed
* `core.hooksPath` support for repos that use shared hook managers
