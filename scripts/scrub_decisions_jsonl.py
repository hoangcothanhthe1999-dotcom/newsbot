#!/usr/bin/env python3
"""Làm sạch hồi tố 'user:pass@' trong tệp decisions.jsonl cũ (GD13-D). Chạy THỦ CÔNG, không tự chạy trong bot/CI.

An toàn dữ liệu:
- Mặc định là DRY-RUN: chỉ đọc, báo cáo số dòng cần đổi (theo số thứ tự dòng, KHÔNG in nội dung/credential).
- --apply: (1) tạo backup nguyên trạng `<tệp>.bak-<sha256[:12]>` (sao chép byte-từng-byte, kiểm sha256; backup CHỨA credential
  gốc → cất riêng, không commit); (2) ghi bản đã làm sạch ra tệp tạm cùng thư mục; (3) kiểm tra; (4) os.replace nguyên tử.
  Tệp gốc chỉ bị thay ở bước cuối; bị ngắt giữa chừng thì tệp gốc và backup vẫn nguyên (tệp tạm thừa có thể xoá).
- Dòng không có userinfo được giữ NGUYÊN TỪNG BYTE (kể cả dòng JSON lỗi). Số dòng không đổi, thứ tự không đổi.
- Dòng JSON hợp lệ có userinfo: che giá trị và khoá bằng userinfo_scrub, ghi lại bằng json.dumps(ensure_ascii=False) như bot.
- Dòng KHÔNG parse được mà có userinfo: che theo văn bản; nếu vẫn còn userinfo thì thay bằng dòng đánh dấu
  {"_unsafe_line": <số dòng>} (bản gốc nằm trong backup) và báo cáo rõ.
- Chạy lại trên tệp đã sạch: không đổi gì, không tạo backup mới (idempotent).
- Từ chối ghi nếu tệp đổi (kích thước/mtime) trong lúc xử lý (có tiến trình khác đang ghi nối tiếp).
Thoát: 0 = ok/đã sạch; 1 = --check còn userinfo; 2 = lỗi/dừng an toàn.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from userinfo_scrub import (
    URL_USERINFO_BROKEN_RE,
    URL_USERINFO_RE,
    scrub_userinfo_obj,
    strip_userinfo_text,
)

# Dạng CŨ của trường "url" (trước GD13-C, `_trace_url` ghi netloc+path, KHÔNG có "scheme://"): "user:pass@host/path".
# Chỉ áp dụng cho trường "url" của bản ghi, nên link hợp lệ kiểu "medium.com/@abc/bài" (có "/" trước "@") không bị đổi.
LEGACY_HOSTPATH_RE = re.compile(r"^[^/?#\s]*@")


def has_userinfo(text):
    return bool(URL_USERINFO_RE.search(text) or URL_USERINFO_BROKEN_RE.search(text))


def _scrub_record(obj):
    new = scrub_userinfo_obj(obj)
    if isinstance(new, dict) and isinstance(new.get("url"), str):
        new["url"] = LEGACY_HOSTPATH_RE.sub("", new["url"])
    return new


def _record_leaks(text):
    """Kiểm tra sau ghi: còn userinfo kiểu mới (scheme://u:p@) hoặc kiểu cũ ở trường url."""
    if has_userinfo(text):
        return True
    try:
        o = json.loads(text)
    except ValueError:
        return False
    return isinstance(o, dict) and isinstance(o.get("url"), str) and bool(LEGACY_HOSTPATH_RE.match(o["url"]))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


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


def process(path, apply=False, check=False, out=sys.stdout):
    if not os.path.isfile(path):
        print(f"LỖI: không thấy tệp {path}", file=sys.stderr)
        return 2
    st0 = os.stat(path)
    with open(path, "rb") as f:
        raw_lines = f.read().splitlines(keepends=True)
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
    summary = {"file": path, "lines": report["lines"], "lines_to_change": need, "json_lines": len(report["changed_json"]),
               "text_lines": len(report["changed_text"]), "unsafe_lines": report["unsafe"], "mode": "apply" if apply else "dry-run"}
    if need == 0:
        print(json.dumps({**summary, "result": "đã sạch, không đổi gì"}, ensure_ascii=False), file=out)
        return 0
    if check and not apply:
        print(json.dumps({**summary, "result": "CÒN userinfo"}, ensure_ascii=False), file=out)
        return 1
    if not apply:
        print(json.dumps({**summary, "result": "dry-run: chưa ghi gì"}, ensure_ascii=False), file=out)
        return 0
    digest = sha256_file(path)[:12]
    backup = f"{path}.bak-{digest}"
    if os.path.exists(backup):
        if sha256_file(backup)[:12] != digest:
            print("LỖI: backup đã tồn tại nhưng khác nội dung, dừng.", file=sys.stderr)
            return 2
    else:
        shutil.copy2(path, backup)
        if sha256_file(backup)[:12] != digest:
            os.remove(backup)
            print("LỖI: backup không khớp sha256, dừng.", file=sys.stderr)
            return 2
    tmp = f"{path}.scrub-tmp"
    with open(tmp, "wb") as f:
        f.writelines(new_lines)
        f.flush()
        os.fsync(f.fileno())
    with open(tmp, "rb") as f:
        out_lines = f.read().splitlines(keepends=True)
    ok = len(out_lines) == len(raw_lines) and not any(_record_leaks(x.decode("utf-8", "surrogateescape")) for x in out_lines)
    ok = ok and all(a == b for a, b in zip(raw_lines, out_lines, strict=True)
                    if (a.decode("utf-8", "surrogateescape").count("@") == 0))
    st1 = os.stat(path)
    if not ok or (st1.st_size, st1.st_mtime_ns) != (st0.st_size, st0.st_mtime_ns):
        os.remove(tmp)
        print("LỖI: kiểm tra sau ghi thất bại hoặc tệp đổi trong lúc xử lý; tệp gốc giữ nguyên.", file=sys.stderr)
        return 2
    os.replace(tmp, path)
    print(json.dumps({**summary, "backup": os.path.basename(backup), "result": "đã làm sạch"}, ensure_ascii=False), file=out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("path", help="đường dẫn decisions.jsonl")
    ap.add_argument("--apply", action="store_true", help="ghi thật (mặc định chỉ dry-run)")
    ap.add_argument("--check", action="store_true", help="thoát 1 nếu còn userinfo (không ghi)")
    a = ap.parse_args(argv)
    return process(a.path, apply=a.apply, check=a.check)


if __name__ == "__main__":
    sys.exit(main())
