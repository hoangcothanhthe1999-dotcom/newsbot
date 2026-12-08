"""GD13-F E3: migration/backup/restore của scripts/scrub_decisions_jsonl.py – symlink, owner/mode, TOCTOU,
lỗi sau os.replace, ngắt giữa chừng, restore khi tệp đích chưa có. Dữ liệu giả lập, có tiêm lỗi."""
import glob
import hashlib
import importlib
import io
import json
import os
import pathlib
import stat
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PW = "FakePassE3"
POSIX = os.name != "nt"
posix_only = pytest.mark.skipif(not POSIX, reason="symlink/quyền/inode POSIX")


@pytest.fixture()
def mig(monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    sys.path.insert(0, ROOT)
    sys.modules.pop("scrub_decisions_jsonl", None)
    m = importlib.import_module("scrub_decisions_jsonl")
    yield m
    sys.path.remove(os.path.join(ROOT, "scripts"))
    sys.path.remove(ROOT)


def _dirty(tmp_path, name="d.jsonl", mode=0o600):
    p = tmp_path / name
    p.write_bytes(
        (json.dumps({"url": f"https://u:{PW}@news.example/a", "title": "t"}) + "\n"
         + json.dumps({"url": "https://news.example/clean"}) + "\n").encode())
    os.chmod(p, mode)
    return str(p)


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _run(mig, fn, *a, **kw):
    out, err = io.StringIO(), io.StringIO()
    old = sys.stderr
    sys.stderr = err
    try:
        code = fn(*a, out=out, **kw)
    finally:
        sys.stderr = old
    return code, out.getvalue(), err.getvalue()


def _leftovers(tmp_path):
    return glob.glob(str(tmp_path / "*.scrub-tmp"))


# ---- Symlink ------------------------------------------------------------------------------------------------------

@posix_only
def test_symlink_target_refused_and_real_file_untouched(mig, tmp_path):
    real = _dirty(tmp_path, "real.jsonl")
    link = str(tmp_path / "link.jsonl")
    os.symlink(real, link)
    sha = _sha(real)
    code, _, err = _run(mig, mig.process, link, apply=True)
    assert code == 2 and "symlink" in err
    assert os.path.islink(link)                      # bản trước E3: link bị thay bằng tệp thường, tệp thật vẫn chứa mật khẩu
    assert _sha(real) == sha and not glob.glob(str(tmp_path / "*.bak-*"))


@posix_only
def test_preexisting_backup_symlink_refused(mig, tmp_path):
    p = _dirty(tmp_path)
    decoy = tmp_path / "decoy"
    decoy.write_bytes(pathlib.Path(p).read_bytes())          # cùng nội dung -> sha khớp, nhưng là link
    os.symlink(decoy, f"{p}.bak-{_sha(p)[:12]}")
    code, _, err = _run(mig, mig.process, p, apply=True)
    assert code == 2 and "symlink" in err
    assert PW in pathlib.Path(p).read_text(encoding="utf-8")     # tệp gốc giữ nguyên


@posix_only
def test_restore_refuses_symlinks(mig, tmp_path):
    p = _dirty(tmp_path)
    assert _run(mig, mig.process, p, apply=True)[0] == 0
    bak = glob.glob(p + ".bak-*")[0]
    link = str(tmp_path / "lnk.jsonl")
    os.symlink(p, link)
    assert _run(mig, mig.restore, link, bak, apply=True)[0] == 2
    blink = str(tmp_path / ("x.jsonl.bak-" + _sha(bak)[:12]))
    os.symlink(bak, blink)
    assert _run(mig, mig.restore, p, blink, apply=True)[0] == 2
    assert PW not in pathlib.Path(p).read_text(encoding="utf-8")  # không khôi phục qua link


# ---- TOCTOU: ghi đồng thời giữa kiểm tra cuối và os.replace ------------------------------------------------------

@posix_only
def test_concurrent_append_during_replace_is_not_lost(mig, tmp_path, monkeypatch):
    p = _dirty(tmp_path)
    real_replace = os.replace
    late = json.dumps({"url": f"https://late:{PW}@news.example/z", "title": "muộn"}) + "\n"

    def racing_replace(src, dst):
        with open(dst, "a", encoding="utf-8") as f:   # bot ghi nối vào tệp CŨ đúng lúc này
            f.write(late)
        real_replace(src, dst)

    monkeypatch.setattr(mig.os, "replace", racing_replace)
    code, out, _ = _run(mig, mig.process, p, apply=True)
    assert code == 0
    text = pathlib.Path(p).read_text(encoding="utf-8")
    assert PW not in text
    assert "news.example/z" in text and "muộn" in text   # bản trước E3: dòng này mất hẳn
    assert json.loads(out)["late_appended_lines"] == 1
    assert len(text.splitlines()) == 3


@posix_only
def test_concurrent_rewrite_during_replace_is_preserved_and_reported(mig, tmp_path, monkeypatch):
    p = _dirty(tmp_path)
    real_replace = os.replace

    def racing_replace(src, dst):
        with open(dst, "r+b") as f:                   # sửa giữa tệp cũ (không phải ghi nối)
            f.write(b"X")
        real_replace(src, dst)

    monkeypatch.setattr(mig.os, "replace", racing_replace)
    code, _, err = _run(mig, mig.process, p, apply=True)
    assert code == 2 and "raced-" in err
    raced = glob.glob(p + ".raced-*")
    assert len(raced) == 1 and stat.S_IMODE(os.stat(raced[0]).st_mode) == 0o600
    assert pathlib.Path(raced[0]).read_bytes().startswith(b"X")


# ---- Lỗi sau os.replace: thông báo phải đúng trạng thái thực -----------------------------------------------------

def test_error_after_replace_reports_true_state(mig, tmp_path, monkeypatch):
    p = _dirty(tmp_path)

    def boom(path):
        raise PermissionError("giả lập")

    monkeypatch.setattr(mig, "_mode", boom)          # _mode chỉ được gọi SAU os.replace
    code, _, err = _run(mig, mig.process, p, apply=True)
    assert code == 2
    assert "SAU khi đã thay" in err                  # bản trước E3: báo "tệp gốc giữ nguyên" dù tệp đã bị thay
    assert "giữ nguyên" not in err
    assert PW not in pathlib.Path(p).read_text(encoding="utf-8")


# ---- Ngắt giữa chừng --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("where", ["replace", "write_tmp"])
def test_interrupt_leaves_original_backup_and_no_tmp(mig, tmp_path, monkeypatch, where):
    p = _dirty(tmp_path)
    sha = _sha(p)

    def stop(*a, **k):
        raise KeyboardInterrupt

    if where == "replace":
        monkeypatch.setattr(mig.os, "replace", stop)
    else:
        real_fsync, calls = os.fsync, []

        def fsync_second_call(fd):                    # lần 1 = backup, lần 2 = tệp tạm -> ngắt khi đang ghi tệp tạm
            calls.append(fd)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real_fsync(fd)

        monkeypatch.setattr(mig.os, "fsync", fsync_second_call)
    with pytest.raises(KeyboardInterrupt):
        mig.process(p, apply=True, out=io.StringIO())
    assert _sha(p) == sha
    assert _leftovers(tmp_path) == []
    baks = glob.glob(p + ".bak-*")
    assert all(_sha(b) == sha for b in baks)


# ---- Owner / mode ---------------------------------------------------------------------------------------------------

@posix_only
@pytest.mark.parametrize("mode", [0o640, 0o644, 0o600])
def test_chown_failure_narrows_mode(mig, tmp_path, monkeypatch, mode):
    p = _dirty(tmp_path, mode=mode)

    def deny(*a, **k):
        raise PermissionError("không phải root")

    monkeypatch.setattr(mig.os, "chown", deny)
    monkeypatch.setattr(mig.os, "stat", _fake_stat_other_owner(os.stat, p))
    code, out, _ = _run(mig, mig.process, p, apply=True)
    assert code == 0
    rep = json.loads(out)
    assert rep["owner_preserved"] is False and rep["mode_narrowed"] is True
    assert stat.S_IMODE(os.lstat(p).st_mode) == (mode & 0o700)


def _fake_stat_other_owner(real_stat, target):
    """Giả lập tệp gốc thuộc user khác: os.stat của tệp tạm trả uid khác gid gốc (chown 'thất bại')."""
    def fake(path, *a, **k):
        r = real_stat(path, *a, **k)
        if str(path).endswith(".scrub-tmp"):
            return os.stat_result((r.st_mode, r.st_ino, r.st_dev, r.st_nlink, r.st_uid + 1, r.st_gid + 1,
                                   r.st_size, int(r.st_atime), int(r.st_mtime), int(r.st_ctime)))
        return r
    return fake


@posix_only
def test_owner_preserved_keeps_mode(mig, tmp_path):
    p = _dirty(tmp_path, mode=0o640)
    code, out, _ = _run(mig, mig.process, p, apply=True)
    rep = json.loads(out)
    assert code == 0 and rep["owner_preserved"] is True and "mode_narrowed" not in rep
    assert stat.S_IMODE(os.lstat(p).st_mode) == 0o640
    assert rep["dir_fsync"] == "ok"


# ---- Restore -------------------------------------------------------------------------------------------------------

@posix_only
def test_restore_missing_target_is_owner_writable(mig, tmp_path):
    p = _dirty(tmp_path, mode=0o444)                  # backup sẽ là 0400
    assert _run(mig, mig.process, p, apply=True)[0] == 0
    bak = glob.glob(p + ".bak-*")[0]
    assert stat.S_IMODE(os.stat(bak).st_mode) == 0o400
    os.remove(p)
    code, out, _ = _run(mig, mig.restore, p, bak, apply=True)
    assert code == 0 and json.loads(out)["target_existed"] is False
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600  # bản trước E3: 0400 -> bot không ghi nối decisions được
    assert _sha(p) == _sha(bak)


def test_restore_refuses_when_target_changes_midway(mig, tmp_path, monkeypatch):
    p = _dirty(tmp_path)
    assert _run(mig, mig.process, p, apply=True)[0] == 0
    bak = glob.glob(p + ".bak-*")[0]
    clean_sha = _sha(p)
    real = mig._write_tmp

    def racing(path, *a, **k):
        res = real(path, *a, **k)
        with open(path, "a", encoding="utf-8") as f:
            f.write('{"late": 1}\n')
        return res

    monkeypatch.setattr(mig, "_write_tmp", racing)
    code, _, err = _run(mig, mig.restore, p, bak, apply=True)
    assert code == 2 and "đổi trong lúc khôi phục" in err
    assert '{"late": 1}' in pathlib.Path(p).read_text(encoding="utf-8")   # không ghi đè mất dòng mới
    assert _sha(p) != clean_sha and _leftovers(tmp_path) == []


def test_full_cycle_roundtrip_hashes(mig, tmp_path):
    p = _dirty(tmp_path)
    sha0 = _sha(p)
    code, out, _ = _run(mig, mig.process, p, apply=True)
    rep = json.loads(out)
    assert code == 0 and rep["sha256_backup"] == sha0 and PW not in pathlib.Path(p).read_text(encoding="utf-8")
    assert _run(mig, mig.process, p, apply=True)[1].count("đã sạch") == 1        # idempotent
    bak = glob.glob(p + ".bak-*")[0]
    code, out, _ = _run(mig, mig.restore, p, bak, apply=True, expect_sha256=sha0)
    assert code == 0 and _sha(p) == sha0
    assert glob.glob(p + ".pre-restore-*")
