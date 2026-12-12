"""PR219 step 3: shadow DB snapshot kept on branch ``shadow-state`` of the private state repo.

Real git repositories (a local bare "origin" plus clones standing in for the ``.newsbot-state`` checkout) and real
SQLite Event Store files; no mocks. Network is a local path, so GitHub-specific behaviour (auth, size limits, GC of
unreachable objects) is not covered here.
"""
from __future__ import annotations

import importlib
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import event_store_shadow_ingest as shadow

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
branch: Any = importlib.import_module("shadow_snapshot_branch")

ITEMS = [{"title": f"Cambodia news {n}", "link": f"https://example.com/{n}", "source": "S", "lang": "en"} for n in range(5)]
NEW = {"title": "new", "link": "https://example.com/new", "source": "S", "lang": "en"}


def norm(t: str) -> str:
    return " ".join(t.lower().split())


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                               "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/usr/local/bin"}).stdout.strip()


@pytest.fixture()
def origin(tmp_path):
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(bare), str(seed)], check=True, capture_output=True)
    (seed / "runtime-state").mkdir()
    (seed / "runtime-state" / "state.json").write_text("{}", encoding="utf-8")
    git(seed, "add", ".")
    git(seed, "commit", "-q", "-m", "state")
    git(seed, "push", "-q", "origin", "HEAD:main")
    yield bare
    shadow.close_all()
    shadow.reset_totals()


def clone(origin: Path, dest: Path) -> Path:
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{origin}", str(dest)], check=True, capture_output=True)
    return dest


def ingest(db: Path, items, monkeypatch):
    monkeypatch.setenv(shadow.ENV_DB, str(db))
    shadow.reset_totals()
    stats = shadow.shadow_ingest(items, normalize=norm, tracking_keys=())
    shadow.close_all()
    return stats


def count(db: Path) -> int:
    con = sqlite3.connect(db)
    try:
        return int(con.execute("SELECT count(*) FROM article").fetchone()[0])
    finally:
        con.close()


def remote_head(origin: Path) -> str:
    out = git(origin, "ls-remote", str(origin), branch.REF)
    return out.split()[0] if out else ""


def first_run(origin: Path, tmp_path: Path, monkeypatch) -> str:
    repo = clone(origin, tmp_path / "run1")
    db = tmp_path / "run1-tmp" / "shadow.db"
    out = branch.restore(repo, db)
    assert out == {"db": str(db), "lease": "", "base": "", "status": "fresh"}
    assert ingest(db, ITEMS, monkeypatch) is not None
    return branch.save(repo, db, out["lease"], out["base"])


def test_first_run_creates_branch_without_touching_main(origin, tmp_path, monkeypatch):
    main_before = git(origin, "rev-parse", "main")
    commit = first_run(origin, tmp_path, monkeypatch)
    assert remote_head(origin) == commit
    assert git(origin, "rev-parse", "main") == main_before
    files = set(git(origin, "ls-tree", "-r", "--name-only", commit).splitlines())
    assert files == {branch.CURRENT, branch.CURRENT + branch.MANIFEST_SUFFIX, branch.README_PATH}
    assert git(origin, "rev-list", "--count", commit) == "1"          # parentless: no history growth
    repo = tmp_path / "run1"
    assert git(repo, "status", "--porcelain") == ""                    # working tree and index untouched
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main"


def test_next_run_restores_continues_and_rotates_two_generations(origin, tmp_path, monkeypatch):
    first = first_run(origin, tmp_path, monkeypatch)
    old_blob = git(origin, "rev-parse", f"{first}:{branch.CURRENT}")
    repo = clone(origin, tmp_path / "run2")
    db = tmp_path / "run2-tmp" / "shadow.db"
    out = branch.restore(repo, db)
    assert out == {"db": str(db), "lease": first, "base": branch.CURRENT, "status": "restored"}
    assert count(db) == 5
    stats = ingest(db, [*ITEMS, NEW], monkeypatch)
    assert stats is not None and (stats.ingested, stats.duplicate) == (1, 5)   # history carried across runs
    second = branch.save(repo, db, out["lease"], out["base"])
    assert remote_head(origin) == second
    assert git(origin, "rev-list", "--count", second) == "1"
    assert git(origin, "rev-parse", f"{second}:{branch.PREV}") == old_blob
    run3 = branch.restore(clone(origin, tmp_path / "run3"), tmp_path / "run3-tmp" / "shadow.db")
    assert run3["status"] == "restored" and count(Path(run3["db"])) == 6


def _push_tree(origin: Path, tmp_path: Path, files: dict[str, bytes]) -> str:
    work = tmp_path / "manual"
    subprocess.run(["git", "init", "-q", "-b", "x", str(work)], check=True)
    for name, data in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_bytes(data)
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "manual")
    git(work, "push", "-q", "-f", str(origin), f"HEAD:{branch.REF}")
    return git(work, "rev-parse", "HEAD")


def test_corrupt_current_falls_back_to_previous_generation(origin, tmp_path, monkeypatch):
    first = first_run(origin, tmp_path, monkeypatch)
    good = {p: subprocess.run(["git", "-c", "safe.bareRepository=all", "-C", str(origin), "cat-file", "blob", f"{first}:{branch.CURRENT}{s}"],
                              check=True, capture_output=True).stdout for p, s in (("gz", ""), ("m", branch.MANIFEST_SUFFIX))}
    sha = _push_tree(origin, tmp_path, {branch.CURRENT: b"garbage", branch.CURRENT + branch.MANIFEST_SUFFIX: good["m"],
                                        branch.PREV: good["gz"], branch.PREV + branch.MANIFEST_SUFFIX: good["m"]})
    db = tmp_path / "fb" / "shadow.db"
    out = branch.restore(clone(origin, tmp_path / "fbrepo"), db)
    assert out == {"db": str(db), "lease": sha, "base": branch.PREV, "status": "restored"}
    assert count(db) == 5


def test_no_usable_snapshot_turns_shadow_off_and_keeps_branch(origin, tmp_path, monkeypatch):
    sha = _push_tree(origin, tmp_path, {branch.CURRENT: b"garbage", branch.CURRENT + branch.MANIFEST_SUFFIX: b"{}"})
    db = tmp_path / "off" / "shadow.db"
    out = branch.restore(clone(origin, tmp_path / "offrepo"), db)
    assert out["db"] == "" and out["status"] == "off" and out["lease"] == sha
    assert not db.exists() and remote_head(origin) == sha


def test_unreachable_repository_turns_shadow_off_instead_of_starting_fresh(origin, tmp_path):
    repo = clone(origin, tmp_path / "net")
    git(repo, "remote", "set-url", "origin", str(tmp_path / "missing.git"))
    out = branch.restore(repo, tmp_path / "net-tmp" / "shadow.db")
    assert out == {"db": "", "lease": "", "base": "", "status": "off"}


def test_existing_target_is_never_overwritten(origin, tmp_path):
    db = tmp_path / "exists.db"
    db.write_bytes(b"keep")
    assert branch.restore(clone(origin, tmp_path / "ex"), db)["status"] == "off"
    assert db.read_bytes() == b"keep"


def test_branch_changed_since_restore_is_not_overwritten(origin, tmp_path, monkeypatch):
    first = first_run(origin, tmp_path, monkeypatch)
    repo = clone(origin, tmp_path / "lease")
    db = tmp_path / "lease-tmp" / "shadow.db"
    out = branch.restore(repo, db)
    assert out["lease"] == first
    other = _push_tree(origin, tmp_path, {"other": b"x"})
    with pytest.raises(branch.BranchError, match="changed since restore"):
        branch.save(repo, db, out["lease"], out["base"])
    assert remote_head(origin) == other


def test_fresh_lease_refuses_to_replace_an_existing_branch(origin, tmp_path, monkeypatch):
    first = first_run(origin, tmp_path, monkeypatch)
    repo = clone(origin, tmp_path / "late")
    db = tmp_path / "late.db"
    assert ingest(db, ITEMS[:1], monkeypatch) is not None
    with pytest.raises(branch.BranchError):
        branch.save(repo, db, "", "")
    assert remote_head(origin) == first


def test_oversized_snapshot_is_skipped_and_branch_unchanged(origin, tmp_path, monkeypatch):
    first = first_run(origin, tmp_path, monkeypatch)
    repo = clone(origin, tmp_path / "big")
    db = tmp_path / "big-tmp" / "shadow.db"
    out = branch.restore(repo, db)
    with pytest.raises(branch.BranchError, match="too large"):
        branch.save(repo, db, out["lease"], out["base"], max_gz_bytes=10)
    assert remote_head(origin) == first


def test_cli_restore_writes_step_outputs_and_save_without_db_is_a_no_op(origin, tmp_path):
    repo = clone(origin, tmp_path / "cli")
    gh_out = tmp_path / "gh_output"
    db = tmp_path / "cli-tmp" / "shadow.db"
    assert branch.main(["restore", "--repo", str(repo), "--db", str(db), "--github-output", str(gh_out)]) == 0
    assert gh_out.read_text(encoding="utf-8").splitlines() == [f"db={db}", "lease=", "base=", "status=fresh"]
    assert branch.main(["save", "--repo", str(repo), "--db", str(db), "--lease", ""]) == 0
    assert remote_head(origin) == ""


def test_cli_save_failure_exits_non_zero_without_raising(origin, tmp_path, monkeypatch):
    first = first_run(origin, tmp_path, monkeypatch)
    db = tmp_path / "x.db"
    assert ingest(db, ITEMS[:1], monkeypatch) is not None
    assert branch.main(["save", "--repo", str(clone(origin, tmp_path / "f")), "--db", str(db), "--lease", "bad"]) == 1
    assert remote_head(origin) == first



WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "newsbot.yml"


def _blocks() -> list[str]:
    """Step blocks of the single job, as text (PyYAML is not a CI dependency)."""
    text = WORKFLOW.read_text(encoding="utf-8")
    return text[text.index("    steps:\n"):].split("\n      - ")[1:]


def _step(name: str) -> tuple[int, str]:
    matches = [(i, b) for i, b in enumerate(_blocks()) if b.startswith(f"name: {name}\n")]
    assert len(matches) == 1, name
    return matches[0]


def test_workflow_wiring_is_enabled_fail_open_and_ordered():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert '\n    env:\n' in text[:text.index("    steps:")]
    assert text.count('NEWSBOT_SHADOW_ENABLED: "1"') == 1                  # step 4: ON; rollback sets "0"
    assert 'NEWSBOT_SHADOW_ENABLED: "0"' not in text
    r_i, restore_step = _step("Khôi phục shadow DB (PR219, không chặn bot)")
    b_i, bot = _step("Chạy bot")
    s_i, state_save = _step("Lưu trạng thái vào kho riêng tư")
    v_i, save_step = _step("Lưu snapshot shadow DB (PR219, không chặn bot)")
    assert r_i < b_i < s_i < v_i
    assert "id: shadow_restore" in restore_step and "continue-on-error: true" in restore_step
    assert "if: env.NEWSBOT_SHADOW_ENABLED == '1'" in restore_step
    assert "NEWSBOT_EVENT_STORE_SHADOW_DB: ${{ steps.shadow_restore.outputs.db }}" in bot
    assert "continue-on-error" not in bot
    assert "continue-on-error: true" in save_step
    assert "if: always() && steps.shadow_restore.outputs.db != ''" in save_step
    for step in (restore_step, save_step):
        assert "${{" not in step[step.index("run:"):]                     # values reach the shell only via env
    assert "shadow" not in state_save                                      # production state save is untouched
    assert "git -C .newsbot-state add -- runtime-state/state.json" in state_save
