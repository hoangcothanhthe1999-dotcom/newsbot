"""Tests for PR #5: mid-session 30-minute state.json sync in newsbot.yml and local git simulations."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from conftest import scrub_secret_env

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "newsbot.yml"


def _valid_state(offset: int) -> str:
    return json.dumps(
        {
            "offset": offset,
            "owner": "111",
            "chats": {"111": {"sent": {}, "titles": []}},
            "items": {},
            "meta": {},
            "channels": [],
        }
    )


def _find_bash() -> str:
    candidates = []
    which_bash = shutil.which("bash")
    if which_bash and "system32" not in which_bash.lower():
        candidates.append(which_bash)
    candidates.extend([r"C:\Program Files\Git\bin\bash.exe", "/bin/bash", "/usr/bin/bash"])
    for cand in candidates:
        if Path(cand).exists():
            return cand
    raise RuntimeError("No usable bash binary found")


def _extract_step_run(step_name: str) -> str:
    wf = WORKFLOW.read_text(encoding="utf-8")
    step_marker = f"      - name: {step_name}\n"
    start = wf.index(step_marker) + len(step_marker)
    next_step = wf.find("\n      - name: ", start)
    block = wf[start:] if next_step == -1 else wf[start:next_step]
    m = re.search(r"        run: \|\n(?P<body>(?:          .*\n|\n)+)", block)
    assert m, f"Could not extract run block for step {step_name}"
    lines = m.group("body").splitlines()
    return "\n".join(line.removeprefix("          ") for line in lines)


def test_newsbot_workflow_has_mid_session_30m_state_sync():
    """Bước Chạy bot dùng fetch+reset --hard (không rebase), dọn sleep mồ côi và giữ tệp khác cuối phiên."""
    run_bot_script = _extract_step_run("Chạy bot")
    assert "sleep 1800 &" in run_bot_script
    assert 'wait "$SLEEP_PID"' in run_bot_script
    assert 'pkill -P "$SYNC_PID"' in run_bot_script
    assert "scripts/validate_private_state.py" in run_bot_script
    assert '_git_sync -C "$SYNC_REPO" fetch origin main && git -C "$SYNC_REPO" reset --hard origin/main' in run_bot_script
    assert '_git_sync -C "$SYNC_REPO" push origin HEAD:main' in run_bot_script
    assert "rebase" not in run_bot_script
    assert "reset --soft" not in run_bot_script
    assert 'cp "$STATE_FILE" "$RUNNER_TEMP/state-end.json"' in run_bot_script
    # Audit 16/12: cuối phiên chỉ chụp state; không còn "reset ... || true" che lỗi trong bước Chạy bot.
    assert "|| true\n          fi\n          exit $BOT_RC" not in run_bot_script
    assert "::warning::" in run_bot_script


def test_newsbot_workflow_preserves_end_of_session_state_save():
    """Bước lưu trạng thái cuối phiên vẫn được giữ nguyên."""
    wf = WORKFLOW.read_text(encoding="utf-8")
    assert "- name: Lưu trạng thái vào kho riêng tư" in wf
    assert (
        "if: always() && steps.private_state_checkout.outcome == 'success' && steps.migration_marker_check.outcome == 'success'"
        in wf
    )
    assert "for i in 1 2 3 4 5 6 7; do" in wf


def _init_bare_and_clones(tmp_path: Path):
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)

    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(bare), str(seed)], check=True)
    subprocess.run(["git", "-C", str(seed), "config", "user.name", "seed"], check=True)
    subprocess.run(["git", "-C", str(seed), "config", "user.email", "seed@example.com"], check=True)
    (seed / "runtime-state").mkdir()
    (seed / "runtime-state" / "state.json").write_text(_valid_state(1), encoding="utf-8")
    (seed / "DOI_CHIEU_TIN_HANG_NGAY.md").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(seed), "add", "."], check=True)
    subprocess.run(["git", "-C", str(seed), "commit", "-q", "-m", "initial"], check=True)
    subprocess.run(["git", "-C", str(seed), "push", "-q", "origin", "main"], check=True)

    work = tmp_path / "workspace"
    work.mkdir()
    (work / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts" / "validate_private_state.py", work / "scripts" / "validate_private_state.py")
    subprocess.run(["git", "clone", "-q", str(bare), str(work / ".newsbot-state")], check=True)
    subprocess.run(["git", "-C", str(work / ".newsbot-state"), "config", "user.name", "newsbot"], check=True)
    subprocess.run(
        ["git", "-C", str(work / ".newsbot-state"), "config", "user.email", "newsbot@example.com"], check=True
    )

    peer = tmp_path / "peer"
    subprocess.run(["git", "clone", "-q", str(bare), str(peer)], check=True)
    subprocess.run(["git", "-C", str(peer), "config", "user.name", "peer"], check=True)
    subprocess.run(["git", "-C", str(peer), "config", "user.email", "peer@example.com"], check=True)

    runner_temp = tmp_path / "runner_temp"
    runner_temp.mkdir()
    return bare, work, peer, runner_temp


def test_git_simulation_two_consecutive_syncs_and_concurrent_other_file_preserved(tmp_path: Path):
    """Mô phỏng git thật:
    (a) đồng bộ giữa phiên 2 lần liên tiếp đều push được lên origin;
    (b) có commit sửa tệp khác (DOI_CHIEU_TIN_HANG_NGAY.md) lên origin giữa phiên -> sau lưu cuối phiên
        tệp đó KHÔNG bị trả về bản cũ và state.json bằng bản cuối.
    """
    bash_bin = _find_bash()
    bare, work, peer, runner_temp = _init_bare_and_clones(tmp_path)

    run_bot_script = _extract_step_run("Chạy bot")
    sync_fn_block = run_bot_script.split("          (\n")[0] if "          (\n" in run_bot_script else run_bot_script.split("(\n  SLEEP_PID")[0]
    end_reset_block = run_bot_script[run_bot_script.index("# Chụp state cuối phiên") : run_bot_script.rindex("exit $BOT_RC")]
    final_save_script = _extract_step_run("Lưu trạng thái vào kho riêng tư")

    state_file = work / ".newsbot-state" / "runtime-state" / "state.json"
    env = scrub_secret_env()  # không chuyển khoá/token thật cho tiến trình con
    env["RUNNER_TEMP"] = runner_temp.as_posix()
    env["STATE_FILE"] = state_file.as_posix()
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"

    def _run_bash(script: str):
        subprocess.run([bash_bin, "-euo", "pipefail", "-c", script], cwd=work, env=env, check=True)

    # Lần đồng bộ giữa phiên #1 (offset=10)
    state_file.write_text(_valid_state(10), encoding="utf-8")
    _run_bash(f"{sync_fn_block}\nsync_state_once")

    # Lần đồng bộ giữa phiên #2 (offset=20)
    state_file.write_text(_valid_state(20), encoding="utf-8")
    _run_bash(f"{sync_fn_block}\nsync_state_once")

    # Kiểm tra cả 2 lần đồng bộ đều đã lên origin
    check1 = tmp_path / "check1"
    subprocess.run(["git", "clone", "-q", str(bare), str(check1)], check=True)
    assert json.loads((check1 / "runtime-state" / "state.json").read_text(encoding="utf-8"))["offset"] == 20

    # Peer sửa tệp khác (sổ lỗi) thành v2 và push lên origin trong lúc phiên đang chạy
    subprocess.run(["git", "-C", str(peer), "pull", "-q", "--rebase", "origin", "main"], check=True)
    (peer / "DOI_CHIEU_TIN_HANG_NGAY.md").write_text("v2\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(peer), "add", "DOI_CHIEU_TIN_HANG_NGAY.md"], check=True)
    subprocess.run(["git", "-C", str(peer), "commit", "-q", "-m", "update DOI v2"], check=True)
    subprocess.run(["git", "-C", str(peer), "push", "-q", "origin", "main"], check=True)

    # Bot ghi state cuối phiên (offset=99), chạy khối chụp state cuối Chạy bot, rồi bước lưu cuối phiên (fetch → reset → chép → kiểm → push)
    state_file.write_text(_valid_state(99), encoding="utf-8")
    _run_bash(f"{sync_fn_block}\n{end_reset_block}")
    _run_bash(final_save_script)

    verify = tmp_path / "verify"
    subprocess.run(["git", "clone", "-q", str(bare), str(verify)], check=True)
    assert (verify / "DOI_CHIEU_TIN_HANG_NGAY.md").read_text(encoding="utf-8") == "v2\n"
    assert json.loads((verify / "runtime-state" / "state.json").read_text(encoding="utf-8"))["offset"] == 99


def test_git_simulation_inherits_checkout_includeif_credentials_into_sync_repo(tmp_path: Path):
    """Tái hiện cơ chế actions/checkout@v7: credentials nằm ở file ngoài qua includeIf.gitdir:.newsbot-state/.git.path.
    SYNC_REPO sau cp -a phải nạp được file credentials đó mà không chạm vào .newsbot-state/runtime-state/state.json.
    """
    bash_bin = _find_bash()
    bare, work, _peer, runner_temp = _init_bare_and_clones(tmp_path)

    state_repo = work / ".newsbot-state"
    cred_file = runner_temp / "git-credentials-test.config"
    # Giả lập credentials/config chỉ nạp được khi includeIf khớp: đổi remote origin của .newsbot-state
    # sang URL không tồn tại và chỉ cho phép phân giải về bare repo thông qua file ngoài cred_file.
    cred_file.write_text(
        f'[url "{bare.as_posix()}"]\n\tinsteadOf = https://blocked-auth-test.invalid/newsbot-ops\n',
        encoding="utf-8",
    )
    subprocess.run(
        ["git", "-C", str(state_repo), "remote", "set-url", "origin", "https://blocked-auth-test.invalid/newsbot-ops"],
        check=True,
    )
    git_dir = (state_repo / ".git").as_posix()
    subprocess.run(
        ["git", "-C", str(state_repo), "config", "--local", f"includeIf.gitdir:{git_dir}.path", cred_file.as_posix()],
        check=True,
    )

    run_bot_script = _extract_step_run("Chạy bot")
    sync_fn_block = run_bot_script.split("(\n  SLEEP_PID")[0]
    state_file = state_repo / "runtime-state" / "state.json"
    orig_head = subprocess.check_output(["git", "-C", str(state_repo), "rev-parse", "HEAD"], text=True).strip()

    env = scrub_secret_env()  # không chuyển khoá/token thật cho tiến trình con
    env["RUNNER_TEMP"] = runner_temp.as_posix()
    env["STATE_FILE"] = state_file.as_posix()
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"

    state_file.write_text(_valid_state(42), encoding="utf-8")
    subprocess.run(
        [bash_bin, "-euo", "pipefail", "-c", f"{sync_fn_block}\nsync_state_once"],
        cwd=work,
        env=env,
        check=True,
    )
    assert subprocess.check_output(["git", "-C", str(state_repo), "rev-parse", "HEAD"], text=True).strip() == orig_head
    assert json.loads(state_file.read_text(encoding="utf-8"))["offset"] == 42

    verify = tmp_path / "verify_cred"
    subprocess.run(["git", "clone", "-q", str(bare), str(verify)], check=True)
    assert json.loads((verify / "runtime-state" / "state.json").read_text(encoding="utf-8"))["offset"] == 42


def test_newsbot_workflow_disables_persisted_credentials_and_hides_token_from_bot():
    """#12: Không lưu persist-credentials trên đĩa; token được gỡ khỏi env của python bot.py và chỉ truyền trong bộ nhớ cho git."""
    wf = WORKFLOW.read_text(encoding="utf-8")
    assert "persist-credentials: true" not in wf
    assert wf.count("persist-credentials: false") >= 2

    run_bot_script = _extract_step_run("Chạy bot")
    assert "unset NEWSBOT_STATE_TOKEN" in run_bot_script
    assert run_bot_script.index("unset NEWSBOT_STATE_TOKEN") < run_bot_script.index("python bot.py")
    assert "GIT_CONFIG_COUNT=1" in run_bot_script
    assert "http.https://github.com/.extraheader" in run_bot_script
    assert 'echo "::add-mask::$_SYNC_AUTH_HEADER"' in run_bot_script

    for step_name in (
        "Khôi phục shadow DB (PR219, không chặn bot)",
        "Khôi phục OSINT Intelligence DB (không chặn bot)",
        "Lưu trạng thái vào kho riêng tư",
        "Lưu snapshot shadow DB (PR219, không chặn bot)",
        "Lưu snapshot OSINT Intelligence DB (không chặn bot)",
    ):
        step_run = _extract_step_run(step_name)
        assert "GIT_CONFIG_COUNT=1" in step_run
        assert "http.https://github.com/.extraheader" in step_run
        assert "unset NEWSBOT_STATE_TOKEN" in step_run
        assert 'echo "::add-mask::$GIT_CONFIG_VALUE_0"' in step_run


def test_git_simulation_token_not_in_bot_env_and_not_on_disk_but_sync_passes(tmp_path: Path):
    """Mô phỏng thực tế: NEWSBOT_STATE_TOKEN không nằm trên đĩa hay trong os.environ của bot.py, nhưng sync_state_once vẫn push được."""
    import base64

    bash_bin = _find_bash()
    bare, work, _peer, runner_temp = _init_bare_and_clones(tmp_path)
    state_repo = work / ".newsbot-state"
    state_file = state_repo / "runtime-state" / "state.json"

    git_log = tmp_path / "git_auth_log.txt"
    git_spy_fn = (
        "git() {\n"
        f'  echo "CMD=$* COUNT=${{GIT_CONFIG_COUNT:-}} KEY0=${{GIT_CONFIG_KEY_0:-}} VAL0=${{GIT_CONFIG_VALUE_0:-}}" >> "{git_log.as_posix()}"\n'
        '  command git "$@"\n'
        "}\n"
    )

    run_bot_script = _extract_step_run("Chạy bot")
    bot_probe = (
        "python -c \"import json, os, subprocess, time; "
        "assert 'NEWSBOT_STATE_TOKEN' not in os.environ; "
        "assert '_SYNC_AUTH_HEADER' not in os.environ; "
        "assert '_SYNC_AUTH_B64' not in os.environ; "
        f"bare = {bare.as_posix()!r}; "
        "deadline = time.time() + 15; "
        "ok = False\n"
        "while time.time() < deadline:\n"
        "    raw = subprocess.check_output(['git', '--git-dir', bare, 'show', 'main:runtime-state/state.json'], text=True)\n"
        "    if json.loads(raw).get('offset') == 77:\n"
        "        ok = True; break\n"
        "    time.sleep(0.2)\n"
        "assert ok\""
    )
    script = git_spy_fn + run_bot_script.replace("sleep 1800 &", "sleep 0.2 &").replace("python bot.py", bot_probe)

    env = scrub_secret_env()  # không chuyển khoá/token thật cho tiến trình con
    env["RUNNER_TEMP"] = runner_temp.as_posix()
    env["STATE_FILE"] = state_file.as_posix()
    env["NEWSBOT_STATE_TOKEN"] = "tok_test_should_not_leak"
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"

    state_file.write_text(_valid_state(77), encoding="utf-8")
    proc = subprocess.run([bash_bin, "-euo", "pipefail", "-c", script], cwd=work, env=env, check=True,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")

    # Xác nhận token không bị ghi vào .git/config của .newsbot-state hay SYNC_REPO
    assert "tok_test_should_not_leak" not in (state_repo / ".git" / "config").read_text(encoding="utf-8")
    sync_cfg = runner_temp / "newsbot-state-sync" / ".git" / "config"
    if sync_cfg.exists():
        assert "tok_test_should_not_leak" not in sync_cfg.read_text(encoding="utf-8")

    expected_b64 = base64.b64encode(b"x-access-token:tok_test_should_not_leak").decode("ascii")
    assert f"::add-mask::AUTHORIZATION: basic {expected_b64}" in proc.stdout
    log_lines = git_log.read_text(encoding="utf-8").splitlines()
    assert any(
        "push origin HEAD:main" in ln
        and "COUNT=1" in ln
        and "KEY0=http.https://github.com/.extraheader" in ln
        and f"VAL0=AUTHORIZATION: basic {expected_b64}" in ln
        for ln in log_lines
    )

    verify = tmp_path / "verify_no_disk_token"
    subprocess.run(["git", "clone", "-q", str(bare), str(verify)], check=True)
    assert json.loads((verify / "runtime-state" / "state.json").read_text(encoding="utf-8"))["offset"] == 77



def test_git_simulation_sync_publishes_decisions_live_and_survives_missing_file(tmp_path: Path):
    """Đồng bộ giữa phiên đẩy đuôi decisions.jsonl lên kho riêng tư; không có tệp thì state.json vẫn đồng bộ."""
    bash_bin = _find_bash()
    bare, work, _peer, runner_temp = _init_bare_and_clones(tmp_path)
    state_file = work / ".newsbot-state" / "runtime-state" / "state.json"
    run_bot_script = _extract_step_run("Chạy bot")
    sync_fn_block = run_bot_script.split("(\n  SLEEP_PID")[0]
    env = scrub_secret_env()
    env["RUNNER_TEMP"] = runner_temp.as_posix()
    env["STATE_FILE"] = state_file.as_posix()
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"

    env["DECISIONS_FILE"] = (work / "decisions.jsonl").as_posix()

    def _sync():
        subprocess.run([bash_bin, "-euo", "pipefail", "-c", f"{sync_fn_block}\nsync_state_once"], cwd=work, env=env, check=True)

    state_file.write_text(_valid_state(5), encoding="utf-8")
    _sync()  # chưa có decisions.jsonl: vẫn đồng bộ state
    v1 = tmp_path / "v1"
    subprocess.run(["git", "clone", "-q", str(bare), str(v1)], check=True)
    assert json.loads((v1 / "runtime-state" / "state.json").read_text(encoding="utf-8"))["offset"] == 5
    assert not (v1 / "runtime-state" / "decisions-live.jsonl").exists()

    (work / "decisions.jsonl").write_text("".join(f'{{"n": {i}}}\n' for i in range(12050)), encoding="utf-8")
    state_file.write_text(_valid_state(6), encoding="utf-8")
    _sync()
    v2 = tmp_path / "v2"
    subprocess.run(["git", "clone", "-q", str(bare), str(v2)], check=True)
    lines = (v2 / "runtime-state" / "decisions-live.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 12000 and lines[-1] == '{"n": 12049}'
    assert json.loads((v2 / "runtime-state" / "state.json").read_text(encoding="utf-8"))["offset"] == 6
