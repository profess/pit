from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from helpers import run, run_pit_raw, run_pit_with_env
from pit.prompts import (
    ClaudePromptSource,
    PromptSourceError,
    encode_claude_project_dir,
    read_claude_transcript,
)


def user_entry(text, *, cwd, ts, uuid, session="sess-1", **extra) -> dict:
    entry = {
        "type": "user",
        "cwd": cwd,
        "sessionId": session,
        "uuid": uuid,
        "timestamp": ts,
        "message": {"role": "user", "content": text},
    }
    entry.update(extra)
    return entry


def write_transcript(path: Path, entries: list[dict | str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [e if isinstance(e, str) else json.dumps(e) for e in entries]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def project_dir(projects_root: Path, cwd: Path) -> Path:
    return projects_root / encode_claude_project_dir(str(cwd))


def test_reads_only_prompts_the_person_typed(tmp_path: Path) -> None:
    repo = (tmp_path / "repo").resolve()
    repo.mkdir()
    cwd = str(repo)
    transcript = tmp_path / "t.jsonl"
    write_transcript(
        transcript,
        [
            {"type": "summary", "summary": "not a message"},
            user_entry("Add a --json flag to pit show", cwd=cwd, ts="2026-05-03T10:00:01Z", uuid="u1"),
            {"type": "assistant", "cwd": cwd, "timestamp": "2026-05-03T10:00:02Z",
             "message": {"role": "assistant", "content": [{"type": "text", "text": "Sure"}]}},
            user_entry([{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}],
                       cwd=cwd, ts="2026-05-03T10:00:03Z", uuid="u2", toolUseResult={"stdout": "ok"}),
            user_entry([{"type": "text", "text": "skill body"}], cwd=cwd,
                       ts="2026-05-03T10:00:04Z", uuid="u3", isMeta=True),
            user_entry("subagent prompt", cwd=cwd, ts="2026-05-03T10:00:05Z", uuid="u4", isSidechain=True),
            user_entry("<local-command-stdout>hi</local-command-stdout>", cwd=cwd,
                       ts="2026-05-03T10:00:06Z", uuid="u5"),
            user_entry("[Request interrupted by user]", cwd=cwd, ts="2026-05-03T10:00:07Z", uuid="u6"),
            user_entry([{"type": "text", "text": "Now add tests"}, {"type": "image", "source": {}}],
                       cwd=cwd, ts="2026-05-03T10:00:08Z", uuid="u7"),
            '{"type": "user", "cwd": "half-written line',
        ],
    )

    prompts = read_claude_transcript(transcript, {repo})

    assert [p.text for p in prompts] == ["Add a --json flag to pit show", "Now add tests"]
    assert prompts[0].id == "claude:sess-1:u1"
    assert prompts[1].timestamp == "2026-05-03T10:00:08Z"


def test_source_only_reads_this_repo_and_its_subdirectories(tmp_path: Path) -> None:
    repo = (tmp_path / "my_repo").resolve()
    (repo / "src").mkdir(parents=True)
    sibling = (tmp_path / "my_repo-other").resolve()
    other = (tmp_path / "elsewhere").resolve()
    projects = tmp_path / "projects"

    write_transcript(project_dir(projects, repo) / "a.jsonl", [
        user_entry("root prompt", cwd=str(repo), ts="2026-05-03T10:00:02Z", uuid="a"),
    ])
    write_transcript(project_dir(projects, repo / "src") / "b.jsonl", [
        user_entry("subdir prompt", cwd=str(repo / "src"), ts="2026-05-03T10:00:01Z", uuid="b"),
    ])
    # Shares the folder-name prefix, but its cwd is a different repository.
    write_transcript(project_dir(projects, sibling) / "c.jsonl", [
        user_entry("sibling prompt", cwd=str(sibling), ts="2026-05-03T10:00:03Z", uuid="c"),
    ])
    write_transcript(project_dir(projects, other) / "d.jsonl", [
        user_entry("other prompt", cwd=str(other), ts="2026-05-03T10:00:04Z", uuid="d"),
    ])

    prompts = ClaudePromptSource(projects, repo).read_prompts()

    assert [p.text for p in prompts] == ["subdir prompt", "root prompt"]  # sorted by time


def test_missing_projects_dir_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(PromptSourceError, match="Claude Code projects path not found"):
        ClaudePromptSource(tmp_path / "nope", tmp_path).read_prompts()


def test_commit_attaches_claude_code_prompts_and_show_prints_them(
    git_repo: Path,
    pit_command_env: dict[str, str],
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    env = dict(pit_command_env, HOME=str(home))
    repo = git_repo.resolve()

    init = run_pit_with_env(git_repo, env, "init", "--source", "claude")
    assert "prompt source: claude" in init.stdout
    config = json.loads((git_repo / ".pit" / "config.json").read_text(encoding="utf-8"))
    assert config["prompt_source"] == {"type": "claude", "path": "~/.claude/projects"}

    transcript = project_dir(home / ".claude" / "projects", repo) / "sess-1.jsonl"
    write_transcript(transcript, [
        user_entry("Fix the off-by-one in the pager", cwd=str(repo), ts="2026-05-03T10:00:01Z", uuid="p1"),
    ])
    (git_repo / "pager.py").write_text("PAGE = 10\n", encoding="utf-8")
    run(["git", "add", "."], cwd=git_repo)
    run(["git", "commit", "-m", "fix pager"], cwd=git_repo, env=env)

    shown = run_pit_with_env(git_repo, env, "show", "HEAD")
    assert "fix pager" in shown.stdout
    assert "--- Prompt 1 ---" in shown.stdout
    assert "Fix the off-by-one in the pager" in shown.stdout

    # A later prompt goes with the next commit only.
    write_transcript(transcript, [
        user_entry("Fix the off-by-one in the pager", cwd=str(repo), ts="2026-05-03T10:00:01Z", uuid="p1"),
        user_entry("Rename PAGE to PAGE_SIZE", cwd=str(repo), ts="2026-05-03T10:05:00Z", uuid="p2"),
    ])
    (git_repo / "pager.py").write_text("PAGE_SIZE = 10\n", encoding="utf-8")
    run(["git", "commit", "-am", "rename constant"], cwd=git_repo, env=env)

    shown = run_pit_with_env(git_repo, env, "show", "HEAD")
    assert "Rename PAGE to PAGE_SIZE" in shown.stdout
    assert "Fix the off-by-one" not in shown.stdout


def test_show_reports_commit_without_prompts(git_repo: Path, pit_command_env: dict[str, str]) -> None:
    run_pit_with_env(git_repo, pit_command_env, "init")
    (git_repo / "a.txt").write_text("a\n", encoding="utf-8")
    run(["git", "add", "a.txt"], cwd=git_repo)
    subprocess.run(["git", "commit", "--no-verify", "-m", "plain"], cwd=git_repo, check=True,
                   capture_output=True)

    shown = run_pit_with_env(git_repo, pit_command_env, "show", "HEAD")
    assert "No pit prompt session found for this commit." in shown.stdout


def test_init_source_switches_existing_repo(git_repo: Path, pit_command_env: dict[str, str]) -> None:
    run_pit_with_env(git_repo, pit_command_env, "init")
    run_pit_with_env(git_repo, pit_command_env, "init", "--source", "claude")
    config = json.loads((git_repo / ".pit" / "config.json").read_text(encoding="utf-8"))
    assert config["prompt_source"]["type"] == "claude"

    doctor = run_pit_raw(git_repo, dict(pit_command_env, HOME="/nonexistent-home"), "doctor")
    assert doctor.returncode == 1
    assert "Claude Code projects path not found" in doctor.stdout
