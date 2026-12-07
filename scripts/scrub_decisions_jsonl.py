#!/usr/bin/env python3
"""Làm sạch hồi tố 'user:pass@' (có hoặc KHÔNG có scheme) trong tệp decisions.jsonl cũ (GD13-D, GD13-E). Chạy THỦ CÔNG, không tự chạy trong bot/CI.

An toàn dữ liệu:
- Mặc định là DRY-RUN: chỉ đọc, báo cáo số dòng cần đổi (theo số thứ tự dòng, KHÔNG in nội dung/credential) và SHA-256 đầy đủ.
- --apply: (1) tạo backup nguyên trạng `<tệp>.bak-<sha256[:12]>` (tên rút gọn cho dễ nhìn; việc KIỂM TRA luôn dùng đủ 64 ký tự) với
  quyền không rộng hơn 0600 (backup CHỨA credential gốc → cất riêng, không commit); (2) ghi bản đã làm sạch ra tệp tạm cùng thư mục
  (mode/owner = của tệp gốc); (3) kiểm tra; (4) os.replace nguyên tử + fsync thư mục. Tệp gốc chỉ bị thay ở bước cuối; bị ngắt giữa chừng
  (lỗi, Ctrl-C) thì tệp tạm được dọn, tệp gốc và backup vẫn nguyên.
- Dòng không có userinfo được giữ NGUYÊN TỪNG BYTE (kể cả dòng JSON lỗi). Số dòng không đổi, thứ tự không đổi.
- Dòng JSON hợp lệ có userinfo: che giá trị và khoá bằng userinfo_scrub, ghi lại bằng json.dumps(ensure_ascii=False) như bot.
- Dòng KHÔNG parse được mà có userinfo: che theo văn bản; nếu vẫn còn userinfo thì thay bằng dòng đánh dấu
  {"_unsafe_line": <số dòng>} (bản gốc nằm trong backup) và báo cáo rõ. Không có dòng nào bị xoá im lặng.
- Chạy lại trên tệp đã sạch: không đổi gì, không tạo backup mới (idempotent).
- Từ chối ghi nếu tệp đổi (kích thước/mtime/SHA-256 đầy đủ) trong lúc xử lý (có tiến trình khác đang ghi nối tiếp).
- --restore BACKUP [--apply]: khôi phục tệp từ backup (dry-run mặc định). Kiểm SHA-256 đầy đủ của backup so với tên (12 ký tự đầu) và,
  nếu có, --expect-sha256 (BẮT BUỘC đủ 64 ký tự hex). Bản đang có được giữ lại ở `<tệp>.pre-restore-<sha256[:12]>`. Không xoá backup.
Script KHÔNG bao giờ tự xoá backup. Thoát: 0 = ok/đã sạch; 1 = --check còn userinfo; 2 = lỗi/dừng an toàn.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from userinfo_scrub import (
    has_userinfo,
    scrub_userinfo_obj,
    strip_userinfo_text,
)

# Dạng CŨ của trường "url" (trước GD13-C, `_trace_url` ghi netloc+path, KHÔNG có "scheme://"): "user:pass@host/path".
# Chỉ áp dụng cho trường "url" của bản ghi, nên link hợp lệ kiểu "medium.com/@abc/bài" (có "/" trước "@") không bị đổi.
LEGACY_HOSTPATH_RE = re.compile(r"^[^/?#\s]*@")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def _scrub_record(obj):
    new = scrub_userinfo_obj(obj)
    if isinstance(new, dict) and isinstance(new.get("url"), str):
        new["url"] = LEGACY_HOSTPATH_RE.sub("", new["url"])
    return new


def _record_leaks(text):
    """Kiểm tra sau ghi: còn userinfo (scheme:// hoặc không scheme) hoặc kiểu cũ ở trường url."""
    if has_userinfo(text):
        return True
    try:
        o = json.loads(text)
    except ValueError:
        return False
    return isinstance(o, dict) and isinstance(o.get("url"), str) and bool(LEGACY_HOSTPATH_RE.match(o["url"]))


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def _backup_mode(mode):
    """Backup chứa credential gốc: không bao giờ rộng hơn tệp gốc và không có quyền nhóm/khác (chỉ giữ bit của chủ), luôn đọc được bởi chủ."""
    return (mode & 0o600) | 0o400


def _secure_copy(src, dst, mode):
    """Sao chép byte-từng-byte src → dst; dst được tạo mới (O_EXCL) với quyền hẹp ngay từ đầu, rồi đặt `mode` và mtime của nguồn."""
    st = os.stat(src)
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(dst, mode)
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    except BaseException:
        if os.path.exists(dst):
            os.remove(dst)
        raise


def _fsync_dir(path):
    try:
        fd = os.open(os.path.dirname(os.path.abspath(path)) or ".", os.O_RDONLY)
    except OSError:       # Windows không mở được thư mục
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_tmp(path, chunks, mode, uid, gid):
    """Ghi `chunks` ra tệp tạm trong CÙNG thư mục với `path` (mkstemp: tên duy nhất, 0600), đặt mode/owner của tệp gốc. Trả tên tệp tạm."""
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".scrub-tmp", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "wb") as f:
            f.writelines(chunks)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        try:
            os.chown(tmp, uid, gid)
        except (AttributeError, PermissionError, OSError):   # không đủ quyền / không hỗ trợ: giữ chủ mới (không rộng hơn); báo cáo ở owner_preserved
            pass
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return tmp


def scrub_line(raw):
    """raw: bytes của 1 dòng (kèm ký tự xuống dòng nếu có). Trả (bytes mới, trạng thái)
    trạng thái: 'same' | 'json' | 'text' | 'unsafe'."""
    text = raw.decode("utf-8", "surrogateescape")
    if "@" not in text:
        return raw, "same"
    body, nl = (text[:-1], "\n") if text.endswith("\n") else (text, "")
    if body.endswith("\r"):
        body, nl = body[:-1], "\r" + nl
    try:
        obj = json.loads(body)
        new_obj = _scrub_record(obj)
        if new_obj == obj:
            return raw, "same"
        new_body = json.dumps(new_obj, ensure_ascii=False)
        if not _record_leaks(new_body):
            return (new_body + nl).encode("utf-8"), "json"
    except (ValueError, RecursionError):
        pass
    if not has_userinfo(body):
        return raw, "same"
    new_body = strip_userinfo_text(body)
    if not has_userinfo(new_body):
        return (new_body + nl).encode("utf-8", "surrogateescape"), "text"
    return None, "unsafe"


def _err(msg):
    print(f"LỖI: {msg}", file=sys.stderr)
    return 2


def process(path, apply=False, check=False, out=sys.stdout):
    if not os.path.isfile(path):
        return _err(f"không thấy tệp {path}")
    with open(path, "rb") as f:
        st0 = os.fstat(f.fileno())
        data = f.read()
    sha_before = sha256_bytes(data)
    raw_lines = data.splitlines(keepends=True)
    new_lines, report = [], {"lines": len(raw_lines), "changed_json": [], "changed_text": [], "unsafe": []}
    for n, raw in enumerate(raw_lines, 1):
        new, status = scrub_line(raw)
        if status == "unsafe":
            marker = json.dumps({"_unsafe_line": n}) + ("\n" if raw.endswith(b"\n") else "")
            new_lines.append(marker.encode())
            report["unsafe"].append(n)
        else:
            new_lines.append(new)
            if status == "json":
                report["changed_json"].append(n)
            elif status == "text":
                report["changed_text"].append(n)
    need = len(report["changed_json"]) + len(report["changed_text"]) + len(report["unsafe"])
    mode0 = stat.S_IMODE(st0.st_mode)
    summary = {"file": path, "lines": report["lines"], "lines_to_change": need, "json_lines": len(report["changed_json"]),
               "text_lines": len(report["changed_text"]), "unsafe_lines": report["unsafe"], "mode": "apply" if apply else "dry-run",
               "sha256_before": sha_before, "mode_before": oct(mode0)}
    if need == 0:
        print(json.dumps({**summary, "result": "đã sạch, không đổi gì"}, ensure_ascii=False), file=out)
        return 0
    if check and not apply:
        print(json.dumps({**summary, "result": "CÒN userinfo"}, ensure_ascii=False), file=out)
        return 1
    if not apply:
        print(json.dumps({**summary, "result": "dry-run: chưa ghi gì"}, ensure_ascii=False), file=out)
        return 0

    backup = f"{path}.bak-{sha_before[:12]}"
    tmp = None
    created_backup = False
    try:
        if os.path.exists(backup):
            if sha256_file(backup) != sha_before:                  # so SHA-256 ĐỦ 64 ký tự, không chỉ phần đầu
                return _err("backup đã tồn tại nhưng khác nội dung (sha256 đầy đủ không khớp), dừng.")
        else:
            _secure_copy(path, backup, _backup_mode(mode0))
            created_backup = True
        sha_backup = sha256_file(backup)
        if sha_backup != sha_before:
            if created_backup:
                os.remove(backup)                                  # chỉ gỡ backup do CHÍNH lần chạy này vừa tạo và đã hỏng
            return _err("backup không khớp sha256 đầy đủ của dữ liệu gốc (hoặc tệp đổi trong lúc sao chép), dừng.")
        tmp = _write_tmp(path, new_lines, mode0, st0.st_uid, st0.st_gid)
        with open(tmp, "rb") as f:
            out_lines = f.read().splitlines(keepends=True)
        ok = len(out_lines) == len(raw_lines) and not any(_record_leaks(x.decode("utf-8", "surrogateescape")) for x in out_lines)
        ok = ok and all(a == b for a, b in zip(raw_lines, out_lines, strict=True)
                        if (a.decode("utf-8", "surrogateescape").count("@") == 0))
        st1 = os.stat(path)
        if not ok or (st1.st_size, st1.st_mtime_ns) != (st0.st_size, st0.st_mtime_ns) or sha256_file(path) != sha_before:
            return _err("kiểm tra sau ghi thất bại hoặc tệp đổi trong lúc xử lý; tệp gốc giữ nguyên.")
        os.replace(tmp, path)
        tmp = None
        _fsync_dir(path)
        st2 = os.stat(path)
        if stat.S_IMODE(st2.st_mode) != mode0:
            os.chmod(path, mode0)
        summary.update(backup=os.path.basename(backup), sha256_backup=sha_backup, sha256_after=sha256_file(path),
                       mode_after=oct(_mode(path)), mode_backup=oct(_mode(backup)),
                       owner_preserved=(st2.st_uid, st2.st_gid) == (st0.st_uid, st0.st_gid))
    except OSError as e:
        return _err(f"{type(e).__name__}: tệp gốc giữ nguyên, backup (nếu có) còn đó.")
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
    print(json.dumps({**summary, "result": "đã làm sạch"}, ensure_ascii=False), file=out)
    return 0


def restore(path, backup, apply=False, expect_sha256=None, out=sys.stdout):
    """Khôi phục `path` từ `backup` (do process() tạo). Dry-run mặc định."""
    if not os.path.isfile(backup):
        return _err(f"không thấy backup {backup}")
    m = re.search(r"\.bak-([0-9a-f]{12})$", backup)
    sha_backup = sha256_file(backup)
    if not m or not sha_backup.startswith(m.group(1)):
        return _err("tên backup không dạng '<tệp>.bak-<12 hex>' hoặc nội dung không khớp tên (sha256), dừng.")
    if expect_sha256 is not None and (not HEX64_RE.match(expect_sha256) or expect_sha256 != sha_backup):
        return _err("--expect-sha256 phải là SHA-256 đầy đủ 64 ký tự hex và khớp backup, dừng.")
    exists = os.path.isfile(path)
    sha_now = sha256_file(path) if exists else ""
    summary = {"file": path, "backup": os.path.basename(backup), "sha256_replaced": sha_now or None, "sha256_restored": sha_backup,
               "mode": "restore-apply" if apply else "restore-dry-run"}
    if sha_now == sha_backup:
        print(json.dumps({**summary, "result": "đã giống backup, không đổi gì"}, ensure_ascii=False), file=out)
        return 0
    if not apply:
        print(json.dumps({**summary, "result": "dry-run: chưa ghi gì"}, ensure_ascii=False), file=out)
        return 0
    tmp = None
    try:
        if exists:
            keep = f"{path}.pre-restore-{sha_now[:12]}"
            if os.path.exists(keep):
                if sha256_file(keep) != sha_now:
                    return _err("tệp '.pre-restore-' đã tồn tại nhưng khác nội dung, dừng.")
            else:
                _secure_copy(path, keep, _backup_mode(_mode(path)))
            summary["pre_restore"] = os.path.basename(keep)
            st = os.stat(path)
            mode, uid, gid = stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid
        else:
            st = os.stat(backup)
            mode, uid, gid = stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid
        with open(backup, "rb") as f:
            blob = f.read()
        if sha256_bytes(blob) != sha_backup:
            return _err("backup đổi trong lúc đọc, dừng.")
        tmp = _write_tmp(path, [blob], mode, uid, gid)
        if sha256_file(tmp) != sha_backup:
            return _err("tệp tạm không khớp sha256 backup, dừng; tệp hiện tại giữ nguyên.")
        os.replace(tmp, path)
        tmp = None
        _fsync_dir(path)
        summary.update(sha256_after=sha256_file(path), mode_after=oct(_mode(path)))
        if summary["sha256_after"] != sha_backup:
            return _err("sau khôi phục sha256 không khớp backup.")
    except OSError as e:
        return _err(f"{type(e).__name__}: tệp hiện tại giữ nguyên.")
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
    print(json.dumps({**summary, "result": "đã khôi phục"}, ensure_ascii=False), file=out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("path", help="đường dẫn decisions.jsonl")
    ap.add_argument("--apply", action="store_true", help="ghi thật (mặc định chỉ dry-run)")
    ap.add_argument("--check", action="store_true", help="thoát 1 nếu còn userinfo (không ghi)")
    ap.add_argument("--restore", metavar="BACKUP", help="khôi phục PATH từ tệp backup (dry-run trừ khi có --apply)")
    ap.add_argument("--expect-sha256", metavar="HEX64", help="với --restore: SHA-256 ĐẦY ĐỦ 64 ký tự mong đợi của backup")
    a = ap.parse_args(argv)
    if a.restore:
        return restore(a.path, a.restore, apply=a.apply, expect_sha256=a.expect_sha256)
    return process(a.path, apply=a.apply, check=a.check)


if __name__ == "__main__":
    sys.exit(main())
