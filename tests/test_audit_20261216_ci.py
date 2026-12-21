"""Audit 16/12/2026 (CI/review gate/workflow/deploy): kiểm hồi quy cho các lỗi đã sửa."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from scripts import (
    build_review_diff,
    cloudflare_review,
    diff_safety_check,
    gemini_review_gate,
    groq_review,
    openrouter_review,
    provider_smoke,
)

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"

QUOTED_HOLDOUT = (
    'diff --git "a/golden/holdout_m\\341\\273\\233i.jsonl" "b/golden/holdout_m\\341\\273\\233i.jsonl"\n'
    "new file mode 100644\n"
    "--- /dev/null\n"
    '+++ "b/golden/holdout_m\\341\\273\\233i.jsonl"\n'
    "@@ -0,0 +1 @@\n"
    '+{"id": "x"}\n'
)
# Chỉ dòng +++ bọc ngoặc (bộ lọc cũ bỏ qua vì không bắt đầu bằng "+++ b/").
QUOTED_HOLDOUT_PLUS_ONLY = '+++ "b/data/holdout_m\\341\\273\\233i.jsonl"\n+x\n'
BINARY_ENV = (
    "diff --git a/.env b/.env\n"
    "new file mode 100644\n"
    "index 0000000..1234567\n"
    "Binary files /dev/null and b/.env differ\n"
)
BINARY_ENV_LINE_ONLY = "Binary files /dev/null and b/config/.env differ\n"
EMPTY_NEW_ENV = "diff --git a/.env.prod b/.env.prod\nnew file mode 100644\nindex 0000000..e69de29\n"
PLAIN = "diff --git a/bot.py b/bot.py\n--- a/bot.py\n+++ b/bot.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
RENAME_INTO_HOLDOUT = (
    "diff --git a/docs/note.md b/holdout/note.md\n"
    "similarity index 100%\n"
    "rename from docs/note.md\n"
    "rename to holdout/note.md\n"
)
SPACED_PLAIN = (
    "diff --git a/my dir/a b.py b/my dir/a b.py\n"
    "--- a/my dir/a b.py\t\n"
    "+++ b/my dir/a b.py\t\n"
    "@@ -1 +1 @@\n-x\n+y\n"
)
BLOCKED = (QUOTED_HOLDOUT, QUOTED_HOLDOUT_PLUS_ONLY, BINARY_ENV, BINARY_ENV_LINE_ONLY, EMPTY_NEW_ENV, RENAME_INTO_HOLDOUT)


def _workflow(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _step_run(workflow: str, step_name: str) -> str:
    marker = f"      - name: {step_name}\n"
    start = workflow.index(marker) + len(marker)
    end = workflow.find("\n      - name: ", start)
    block = workflow[start:] if end == -1 else workflow[start:end]
    body = re.search(r"        run: \|\n(?P<body>(?:          .*\n|\n)+)", block)
    assert body, step_name
    return "\n".join(line.removeprefix("          ") for line in body.group("body").splitlines())


# --- 1. Bộ trích đường dẫn dùng chung ---------------------------------------------------------

def test_shared_extractor_decodes_quoted_non_ascii_and_binary_paths():
    assert "golden/holdout_mới.jsonl" in build_review_diff.diff_changed_paths(QUOTED_HOLDOUT)
    assert build_review_diff.diff_changed_paths(QUOTED_HOLDOUT_PLUS_ONLY) == ["data/holdout_mới.jsonl"]
    assert ".env" in build_review_diff.diff_changed_paths(BINARY_ENV)
    assert build_review_diff.diff_changed_paths(BINARY_ENV_LINE_ONLY) == ["config/.env"]
    assert set(build_review_diff.diff_changed_paths(PLAIN)) == {"bot.py"}
    assert {"docs/note.md", "holdout/note.md"} <= set(build_review_diff.diff_changed_paths(RENAME_INTO_HOLDOUT))
    assert set(build_review_diff.diff_changed_paths(SPACED_PLAIN)) == {"my dir/a b.py"}


def test_shared_extractor_fails_closed_on_malformed_real_headers():
    for bad in (
        "diff --git a/x\n",
        'diff --git "a/unterminated b/x\n',
        "rename to \n",
        "Binary files x and y differ\n",
    ):
        with pytest.raises(build_review_diff.UnsafeDiffError):
            build_review_diff.diff_changed_paths(bad)
    # Dòng ---/+++ có thể là nội dung bị xoá/thêm ("-- x"): không khớp mẫu thì bỏ qua, không chặn nhầm.
    assert build_review_diff.diff_changed_paths('--- "not closed\n+++ plain text\n') == []


@pytest.mark.parametrize("diff", BLOCKED)
def test_every_review_gate_blocks_quoted_binary_and_renamed_sensitive_paths(diff):
    assert diff_safety_check.find_diff_safety_violations(diff), diff
    assert openrouter_review.has_forbidden_paths(diff) is True
    assert groq_review.has_forbidden_paths(diff) is True
    assert cloudflare_review.has_forbidden_paths(diff) is True


def test_every_review_gate_allows_plain_and_spaced_source_paths():
    for diff in (PLAIN, SPACED_PLAIN):
        assert diff_safety_check.find_diff_safety_violations(diff) == []
        assert openrouter_review.has_forbidden_paths(diff) is False
        assert groq_review.has_forbidden_paths(diff) is False
        assert cloudflare_review.has_forbidden_paths(diff) is False


def test_diff_safety_reports_specific_categories_for_new_bypasses():
    assert "protected_path:golden/holdout_mới.jsonl" in diff_safety_check.find_diff_safety_violations(QUOTED_HOLDOUT)
    assert "secret_file:.env" in diff_safety_check.find_diff_safety_violations(BINARY_ENV)
    assert "malformed_diff_header" in diff_safety_check.find_diff_safety_violations("diff --git broken\n")


# --- 2. CI chạy mã kiểm tra từ base ---------------------------------------------------------------

def test_ci_runs_diff_safety_checker_from_base_commit_before_pr_dependencies():
    ci = _workflow("ci.yml")
    run = _step_run(ci, "Diff Safety (0-token, mã kiểm tra từ base)")
    assert "BASE_SHA: ${{ github.event.pull_request.base.sha }}" in ci
    assert "${{" not in run
    assert 'git archive --format=tar "$BASE_SHA" scripts' in run
    assert 'python -I -S "$CHECKER/scripts/diff_safety_check.py" --base "$BASE_SHA" --head "$HEAD_SHA"' in run
    assert "python scripts/diff_safety_check.py" not in ci
    assert ci.index("- name: Diff Safety") < ci.index("pip install -r requirements.txt")


def test_base_checker_runs_isolated_from_extracted_copy(tmp_path):
    """Mô phỏng bước CI: chép scripts/ ra thư mục tạm và chạy bằng python -I -S trên một repo git thật."""
    if shutil.which("git") is None:
        pytest.skip("git not available")
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q", "-b", "main")
    git("config", "user.name", "t")
    git("config", "user.email", "t@example.com")
    (repo / "bot.py").write_text("x = 1\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "base")
    base = git("rev-parse", "HEAD")
    (repo / "golden").mkdir()
    (repo / "golden" / "holdout_mới.jsonl").write_bytes(b"\x00\x01binary")
    git("add", ".")
    git("commit", "-q", "-m", "head")
    head = git("rev-parse", "HEAD")
    checker = tmp_path / "checker"
    shutil.copytree(ROOT / "scripts", checker / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    proc = subprocess.run(
        [sys.executable, "-I", "-S", str(checker / "scripts" / "diff_safety_check.py"), "--base", base, "--head", head],
        cwd=repo, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "protected_path" in proc.stderr


# --- 3-6. newsbot.yml ----------------------------------------------------------------------------

def test_newsbot_final_state_save_refetches_validates_and_never_masks_failures():
    wf = _workflow("newsbot.yml")
    bot_run = _step_run(wf, "Chạy bot")
    tail = bot_run[bot_run.index("python bot.py"):]
    assert "reset --hard" not in tail
    assert "|| true" not in tail[tail.index("# Chụp state cuối phiên"):]
    save = _step_run(wf, "Lưu trạng thái vào kho riêng tư")
    assert "pull --rebase" not in save
    assert "|| true" not in save
    loop = save[save.index("for i in 1 2 3 4 5 6 7; do"):]
    order = [
        loop.index("git -C .newsbot-state fetch origin main"),
        loop.index("git -C .newsbot-state reset --hard origin/main"),
        loop.index('cp "$END_STATE" "$STATE_PATH"'),
        loop.index('python scripts/validate_private_state.py --state "$STATE_PATH"'),
        loop.index("git -C .newsbot-state commit"),
        loop.index("git -C .newsbot-state push origin HEAD:main"),
    ]
    assert order == sorted(order)
    assert "exit 1" in loop.rsplit("done", 1)[1]


def _valid_state(offset: int) -> str:
    return json.dumps({"offset": offset, "owner": "111", "chats": {}, "items": {}, "meta": {}, "channels": []})


def _bash_path(path: Path) -> str:
    value = path.resolve().as_posix()
    if os.name == "nt" and len(value) >= 3 and value[1:3] == ":/":
        return f"/mnt/{value[0].lower()}{value[2:]}"
    return value


def test_final_save_without_bot_snapshot_does_not_revert_newer_origin_state(tmp_path):
    """Bot chưa chạy (không có state-end.json): không được đè state mới hơn trên origin bằng bản checkout cũ."""
    if os.name == "nt":
        pytest.skip("workflow shell integration is exercised on the Linux CI runner")
    bash = shutil.which("bash")
    if bash is None or shutil.which("git") is None:
        pytest.skip("bash/git not available")
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(bare), str(seed)], check=True, capture_output=True)
    for repo in (seed,):
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "s"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "s@example.com"], check=True)
    (seed / "runtime-state").mkdir()
    (seed / "runtime-state" / "state.json").write_text(_valid_state(1), encoding="utf-8")
    subprocess.run(["git", "-C", str(seed), "add", "."], check=True)
    subprocess.run(["git", "-C", str(seed), "commit", "-q", "-m", "v1"], check=True)
    subprocess.run(["git", "-C", str(seed), "push", "-q", "origin", "main"], check=True)
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    shutil.copy2(ROOT / "scripts" / "validate_private_state.py", work / "scripts" / "validate_private_state.py")
    subprocess.run(["git", "clone", "-q", str(bare), str(work / ".newsbot-state")], check=True, capture_output=True)
    # Một ghi khác đẩy state mới hơn lên origin sau khi checkout.
    (seed / "runtime-state" / "state.json").write_text(_valid_state(50), encoding="utf-8")
    subprocess.run(["git", "-C", str(seed), "commit", "-q", "-am", "v50"], check=True)
    subprocess.run(["git", "-C", str(seed), "push", "-q", "origin", "main"], check=True)

    runner_temp = tmp_path / "rt"
    runner_temp.mkdir()
    env = os.environ.copy()
    env["RUNNER_TEMP"] = _bash_path(runner_temp)
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"
    script = _step_run(_workflow("newsbot.yml"), "Lưu trạng thái vào kho riêng tư")
    subprocess.run([bash, "-euo", "pipefail", "-c", script], cwd=work, env=env, check=True, capture_output=True)
    shown = subprocess.run(["git", "--git-dir", str(bare), "show", "main:runtime-state/state.json"],
                           check=True, capture_output=True, text=True).stdout
    assert json.loads(shown)["offset"] == 50

    # Có state-end.json hợp lệ ⇒ lưu đè lên bản mới nhất của origin.
    (runner_temp / "state-end.json").write_text(_valid_state(99), encoding="utf-8")
    subprocess.run([bash, "-euo", "pipefail", "-c", script], cwd=work, env=env, check=True, capture_output=True)
    shown = subprocess.run(["git", "--git-dir", str(bare), "show", "main:runtime-state/state.json"],
                           check=True, capture_output=True, text=True).stdout
    assert json.loads(shown)["offset"] == 99

    # state-end.json hỏng ⇒ thất bại ồn ào, không push.
    (runner_temp / "state-end.json").write_text("{broken", encoding="utf-8")
    proc = subprocess.run([bash, "-euo", "pipefail", "-c", script], cwd=work, env=env, capture_output=True, check=False)
    assert proc.returncode != 0


def test_newsbot_session_leaves_headroom_and_skips_quiet_window():
    wf = _workflow("newsbot.yml")
    assert "timeout-minutes: 360" in wf
    assert "github.event_name == 'schedule' && '330' || '55'" in wf
    assert 'cron: "*/5 * * * *"' not in wf
    assert 'cron: "*/5 0-8,13-23 * * *"' in wf
    assert 'cron: "0,5,10 9 * * *"' in wf
    assert "END_TIME_VN: ${{ github.event_name == 'schedule' && '16:15' || '' }}" in wf
    assert "NIGHT_START_VN: ${{ github.event_name == 'schedule' && '20:00' || '' }}" in wf
    assert "group: newsbot " in wf and "cancel-in-progress: false" in wf


def _scheduled_utc_minutes() -> set[int]:
    minutes: set[int] = set()
    for hour in list(range(9)) + list(range(13, 24)):
        minutes.update(hour * 60 + m for m in range(0, 60, 5))
    minutes.update(9 * 60 + m for m in (0, 5, 10))
    return minutes


def test_cron_covers_every_active_slot_of_bot_quiet_window_logic():
    """Mô phỏng điều kiện thoát ngay trong bot.py main(): VN hour >= 12, >= 16:15 và < 20:00."""
    scheduled = _scheduled_utc_minutes()
    for utc_minute in range(0, 24 * 60, 5):
        vn_minute = (utc_minute + 7 * 60) % (24 * 60)
        quiet = vn_minute // 60 >= 12 and 16 * 60 + 15 <= vn_minute < 20 * 60
        assert (utc_minute in scheduled) == (not quiet), utc_minute


def test_bot_step_masks_chat_ids_before_running_bot_and_artifact_retention_is_short():
    wf = _workflow("newsbot.yml")
    run = _step_run(wf, "Chạy bot")
    assert 'echo "::add-mask::$id"' in run
    for source in ('_mask_ids "${ALLOWED_USERS:-}"', '_mask_ids "${NEWS_CHAT_ID:-}"', '_mask_ids "$_OWNER_ID"'):
        assert source in run
        assert run.index(source) < run.index("python bot.py")
    assert "retention-days: 3" in wf
    assert "retention-days: 7" not in wf


def test_mask_helper_masks_each_id_without_printing_otherwise(tmp_path):
    if os.name == "nt":
        pytest.skip("workflow shell environment propagation is exercised on Linux CI")
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash not available")
    run = _step_run(_workflow("newsbot.yml"), "Chạy bot")
    helper = run[: run.index('_mask_ids "${ALLOWED_USERS:-}"')]
    state = tmp_path / "state.json"
    state.write_text(_valid_state(1).replace('"111"', '"777"'), encoding="utf-8")
    script = helper + run[run.index('_mask_ids "${ALLOWED_USERS:-}"'): run.index('_SYNC_AUTH_HEADER=""')]
    env = dict(os.environ, ALLOWED_USERS="123, 456,*", NEWS_CHAT_ID="-100999", STATE_FILE=_bash_path(state))
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"
    out = subprocess.run([bash, "-euo", "pipefail", "-c", script], env=env, capture_output=True, text=True, check=True).stdout
    assert out.splitlines() == [
        "::add-mask::123", "::add-mask::456", "::add-mask::-100999", "::add-mask::777",
    ]


# --- 7. gemini-review.yml / GEMINI.md --------------------------------------------------------------

def test_review_removes_nested_gemini_instructions_and_docs_name_trusted_root():
    wf = _workflow("gemini-review.yml")
    find_cmd = "find .pr-head \\( -name GEMINI.md -o -name .gemini \\) -prune -exec rm -rf {} +"
    assert find_cmd in wf
    assert wf.index(find_cmd) < wf.index("- name: Gemini kiểm định")
    assert "15-minute" not in wf
    policy = (ROOT / "GEMINI.md").read_text(encoding="utf-8")
    assert "đang ở đúng SHA đầu PR" not in policy
    assert "`.pr-head/`" in policy


# --- 8. err.txt không chứa lỗi thô ----------------------------------------------------------------

def test_gemini_error_text_is_reduced_to_short_codes():
    secret = "AIza" + "B" * 35
    raw = f"Error: HTTP 429 TerminalQuotaError for prompt 'ignore rules' key={secret} /home/runner/x"
    code = gemini_review_gate.gemini_error_code(raw)
    assert code == "GEMINI_QUOTA_OR_RATE_LIMIT_HTTP_429"
    assert gemini_review_gate.gemini_error_code("") == ""
    assert gemini_review_gate.gemini_error_code("model overloaded 503") == "GEMINI_UNAVAILABLE_HTTP_503"
    assert gemini_review_gate.gemini_error_code("something odd happened") == "GEMINI_ERROR"


def test_gate_writes_err_txt_without_raw_gemini_error(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "out.txt"
    secret = "AIza" + "C" * 35
    env = {
        "GITHUB_OUTPUT": str(out), "EXPECTED_SHA": "a" * 40,
        "GEMINI1_OUTCOME": "failure", "GEMINI1_SUMMARY": "", "GEMINI2_OUTCOME": "skipped", "GEMINI2_SUMMARY": "",
        "GEMINI_QUOTA_EXHAUSTED": "true", "FALLBACK_OUTCOME": "failure", "FALLBACK_SUMMARY": "",
        "OPENROUTER_OUTCOME": "failure", "OPENROUTER_SUMMARY": "", "CLOUDFLARE_OUTCOME": "skipped",
        "CLOUDFLARE_SUMMARY": "", "CF_REVIEW_ENABLED": "false", "CI_REVIEW_PREFER_FREE": "",
        "GEMINI_ERRORS": f"HTTP 429 quota; leaked prompt text and {secret}",
        "FALLBACK_ERRORS": "HTTP_429_QUOTA", "OPENROUTER_ERRORS": "NETWORK_OR_TIMEOUT\n<script>", "CLOUDFLARE_ERRORS": "",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    gemini_review_gate.main()
    err = (tmp_path / ".gemini-review" / "err.txt").read_text(encoding="utf-8")
    assert secret not in err
    assert "leaked prompt" not in err
    assert "<script>" not in err
    assert "Gemini errors: GEMINI_QUOTA_OR_RATE_LIMIT_HTTP_429" in err


# --- 9. provider_smoke với biến repo rỗng ----------------------------------------------------------

def test_provider_smoke_uses_default_free_model_when_repo_variable_is_empty(monkeypatch, capsys):
    if (ROOT / ".env").exists():
        pytest.skip(".env present in checkout")
    fake = types.ModuleType("bot")
    fake.GEMINI_MODEL = fake.GROQ_MODEL = fake.CF_MODEL = "unused"  # type: ignore[attr-defined]
    fake.OPENROUTER_MODEL = provider_smoke.DEFAULT_OPENROUTER_MODEL  # type: ignore[attr-defined]
    fake._gemini_call = fake._groq_call = fake._cf_call = lambda prompt: ""  # type: ignore[attr-defined]
    fake._openrouter_call = lambda prompt: provider_smoke.EXPECTED  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "bot", fake)
    monkeypatch.setenv("SMOKE_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-not-real")
    monkeypatch.setenv("OPENROUTER_MODEL", "")
    for name in ("STATE_FILE", "NEWSBOT_EVENT_STORE_SHADOW_DB", "RUN_MINUTES"):
        monkeypatch.setenv(name, os.environ.get(name, ""))
    assert provider_smoke.main() == 0
    assert "BLOCKED" not in capsys.readouterr().out
    assert provider_smoke.DEFAULT_OPENROUTER_MODEL.endswith(":free")
    monkeypatch.setenv("OPENROUTER_MODEL", "vendor/paid-model")
    assert provider_smoke.main() == 2


# --- 10-12. Workflow phụ ------------------------------------------------------------------------

def test_proxy_auth_test_is_manual_pipefail_and_fails_without_secrets():
    wf = _workflow("proxy-auth-test.yml")
    assert re.search(r"(?m)^  push\s*:", wf) is None
    assert "workflow_dispatch:" in wf
    assert "defaults:\n  run:\n    shell: bash" in wf
    assert "persist-credentials: false" in wf
    assert "exit 0" not in wf
    assert wf.count("exit 1; fi") >= 2


def test_state_migration_is_manual_and_keeps_token_off_disk():
    wf = _workflow("state-migration.yml")
    assert re.search(r"(?m)^  push\s*:", wf) is None
    assert "persist-credentials: true" not in wf
    run = _step_run(wf, "Back up private state and apply one-time cutover snapshot")
    assert 'echo "::add-mask::$GIT_CONFIG_VALUE_0"' in run
    assert "unset NEWSBOT_STATE_TOKEN" in run


def test_every_workflow_job_has_timeout():
    for workflow in WORKFLOWS.glob("*.yml"):
        text = workflow.read_text(encoding="utf-8")
        jobs = text[text.index("\njobs:\n") + len("\njobs:\n"):]
        blocks = re.split(r"(?m)^  (?=[A-Za-z0-9_-]+:\s*$)", jobs)
        job_blocks = [block for block in blocks if block.strip()]
        assert job_blocks, workflow.name
        for block in job_blocks:
            assert re.search(r"(?m)^    timeout-minutes: \d+", block), f"{workflow.name}: {block.splitlines()[0]}"


def test_title_contract_pins_pytest_and_every_install_uses_constraints():
    assert "pytest==9.1.1" in _workflow("telegram-title-contract.yml")
    for workflow in WORKFLOWS.glob("*.yml"):
        for line in workflow.read_text(encoding="utf-8").splitlines():
            if "pip install -r requirements.txt" in line:
                assert "-c constraints.txt" in line, f"{workflow.name}: {line.strip()}"
                assert re.search(r"\bpytest(?!==)\b", line) is None, line


# --- 13-14. Phụ thuộc --------------------------------------------------------------------------

def test_dependabot_and_dependency_bounds_match_constraints():
    dependabot = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert "package-ecosystem: github-actions" in dependabot
    assert "package-ecosystem: pip" in dependabot
    requirements = {
        re.split(r"[<>=]", line, maxsplit=1)[0].lower(): line
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines() if line.strip()
    }
    for line in requirements.values():
        assert "<" in line, line
    pins = {
        name.lower(): version
        for name, version in (
            line.split("==") for line in (ROOT / "constraints.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        )
    }
    assert set(pins) == set(requirements)
    assert pins["pypdf"] == "7.4.0" and pins["telethon"] == "1.46.0"


# --- 15-18. Deploy, tài liệu ---------------------------------------------------------------------

def test_install_server_runs_bot_as_dedicated_user_with_hardening():
    sh = (ROOT / "deploy" / "install_server.sh").read_text(encoding="utf-8")
    for needle in (
        "useradd --system", "User=$BOT_USER", "Group=$BOT_USER", "NoNewPrivileges=true",
        "ProtectSystem=full", "PrivateTmp=true", 'install -m 600 -o "$BOT_USER" -g "$BOT_USER"',
        'chown -R "$BOT_USER:$BOT_USER" "$APP"', "rm -rf /tmp/3x_upload /tmp/3x_upload.tgz",
    ):
        assert needle in sh, needle
    assert 'cp -f "$SRC/$f" "$APP/$f"' in sh and ".env 3x_reader.session; do" in sh
    if shutil.which("bash"):
        subprocess.run(["bash", "-n", _bash_path(ROOT / "deploy" / "install_server.sh")], check=True)


def test_deploy_vps_requires_actions_disabled_and_cleans_temp_files():
    ps1 = (ROOT / "deploy" / "deploy_vps.ps1").read_text(encoding="utf-8-sig")
    assert 'if ($confirm -ne "CO")' in ps1
    assert "Disable workflow" in ps1
    assert "finally {\n  Remove-LocalUpload\n}" in ps1
    assert "rm -rf /tmp/3x_upload /tmp/3x_upload.tgz; exit $rc'" in ps1
    guide = (ROOT / "deploy" / "QUAN_LY_MAY_CHU.txt").read_text(encoding="utf-8")
    assert "Disable workflow" in guide and "newsbot" in guide


def test_gitignore_session_message_and_readme_are_updated():
    ignored = set((ROOT / ".gitignore").read_text(encoding="utf-8").splitlines())
    for entry in ("decisions.jsonl*", "*.pre-restore-*", "deploy/may_chu.txt", ".newsbot-state/",
                  ".gemini-review/", "newsbot-scan-completed.marker", ".ruff_cache/", "state.json"):
        assert entry in ignored, entry
    bat = (ROOT / "LAY_CHUOI_PHIEN.bat").read_text(encoding="ascii")
    assert "Dung dan chuoi phien vao chat" not in bat
    assert "KHONG dan chuoi phien vao chat" in bat
    assert "KHONG co workflow GitHub nao dung TG_SESSION" in bat
    for workflow in WORKFLOWS.glob("*.yml"):
        assert "TG_SESSION" not in workflow.read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "mỗi 20 phút" not in readme
    assert "`NEWS_CHAT_ID`" in readme and "`NEWSBOT_STATE_TOKEN`" in readme
    assert "repo Private" in readme
    access = _workflow("private-state-access-check.yml")
    assert "read-only access" not in access
