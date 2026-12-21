#!/usr/bin/env bash
# Cài / cập nhật bot 3X trên máy chủ Ubuntu (script cài cần quyền root; BOT chạy bằng user riêng "newsbot").
# Được gọi tự động bởi "DUA_LEN_MAY_CHU.bat" – không cần chạy tay.
# LƯU Ý: trước khi chạy bot trên VPS phải TẮT workflow NewsBot trên GitHub Actions
# (hai nơi cùng chạy = tin gửi trùng + Telegram báo lỗi 409 Conflict).
set -e
SRC="$(cd "$(dirname "$0")/.." && pwd)"   # thư mục vừa giải nén
APP="${APP:-/opt/3x}"
BOT_USER="${BOT_USER:-newsbot}"
# Gói tải lên chứa .env và phiên Telegram: luôn xoá /tmp/3x_upload* khi script kết thúc (kể cả khi lỗi).
if [ "$SRC" = "/tmp/3x_upload" ]; then
  trap 'rm -rf /tmp/3x_upload /tmp/3x_upload.tgz' EXIT
fi
echo "==> Cài Python và công cụ cần thiết..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -y -qq
apt-get install -y -qq python3 python3-venv python3-pip unzip tzdata >/dev/null
timedatectl set-timezone Asia/Ho_Chi_Minh 2>/dev/null || true
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "LOI: bot can Python >= 3.11 (dung 'from datetime import UTC'); may chu dang co $(python3 --version 2>&1)." >&2
  echo "     Dung Ubuntu 24.04, hoac cai python3.12 (vd: PPA deadsnakes) roi chay lai." >&2
  exit 1
fi

echo "==> Tạo user hệ thống $BOT_USER (bot không chạy bằng root)..."
if ! id -u "$BOT_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$APP" --no-create-home --shell /usr/sbin/nologin "$BOT_USER"
fi

echo "==> Chép mã nguồn vào $APP ..."
mkdir -p "$APP"
systemctl stop 3x-bot 2>/dev/null || true
for f in "$SRC"/*.py; do
  [ -f "$f" ] || continue
  base="$(basename "$f")"
  case "$base" in
    test_*.py) continue ;;
  esac
  cp -f "$f" "$APP/$base"
done
for f in requirements.txt constraints.txt README.md; do
  if [ -f "$SRC/$f" ]; then cp -f "$SRC/$f" "$APP/$f"; fi
done
# Token và phiên đăng nhập Telegram: chỉ user bot đọc được (600).
for f in .env 3x_reader.session; do
  if [ -f "$SRC/$f" ]; then install -m 600 -o "$BOT_USER" -g "$BOT_USER" "$SRC/$f" "$APP/$f"; fi
done
mkdir -p "$APP/scripts" && cp -rf "$SRC/scripts/." "$APP/scripts/" 2>/dev/null || true
mkdir -p "$APP/assets" && cp -rf "$SRC/assets/." "$APP/assets/" 2>/dev/null || true
# Dữ liệu theo dõi (chủ đề, từ khoá, tin đã gửi): chỉ chép lần đầu, KHÔNG ghi đè dữ liệu đang chạy trên máy chủ
if [ ! -f "$APP/state.json" ] && [ -f "$SRC/state.json" ]; then
  install -m 600 -o "$BOT_USER" -g "$BOT_USER" "$SRC/state.json" "$APP/state.json"
fi
if [ -f "$APP/.env" ]; then
  sed -i 's/\r$//' "$APP/.env"
  chown "$BOT_USER:$BOT_USER" "$APP/.env"
  chmod 600 "$APP/.env"
fi

# Chưa khai báo chủ bot thì người lạ nhắn /start đầu tiên sẽ thành chủ: dừng trước khi cài.
owner_ok=0
if [ -f "$APP/.env" ] && grep -Eq '^[[:space:]]*(TELEGRAM_OWNER_ID|ALLOWED_USERS)[[:space:]]*=[[:space:]]*["'"'"']?[0-9]' "$APP/.env"; then
  owner_ok=1
elif [ -f "$APP/state.json" ] && python3 -c 'import json,sys; o=json.load(open(sys.argv[1], encoding="utf-8")).get("owner"); sys.exit(0 if isinstance(o, int) and not isinstance(o, bool) or (isinstance(o, str) and o.strip().lstrip("-").isdigit()) else 1)' "$APP/state.json" 2>/dev/null; then
  owner_ok=1
fi
if [ "$owner_ok" != "1" ]; then
  echo "LỖI: chưa khai báo chủ bot. Mở file .env, thêm dòng TELEGRAM_OWNER_ID=<ID Telegram dạng số của Boss>" >&2
  echo "     (hoặc ALLOWED_USERS=<ID số>), rồi chạy lại DUA_LEN_MAY_CHU.bat. Hỏi @userinfobot trên Telegram để biết ID." >&2
  exit 1
fi

echo "==> Cài thư viện Python..."
[ -x "$APP/.venv/bin/python" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
if [ -f "$APP/constraints.txt" ]; then
  "$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt" -c "$APP/constraints.txt"
else
  "$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
fi

echo "==> Tạo dịch vụ tự chạy 24/7 (tự khởi động lại khi lỗi hoặc khi máy chủ khởi động lại)..."
cat > /etc/systemd/system/3x-bot.service <<UNIT
[Unit]
Description=3X - Bot Telegram san tin nong
After=network-online.target
Wants=network-online.target

[Service]
User=$BOT_USER
Group=$BOT_USER
NoNewPrivileges=true
ProtectSystem=full
PrivateTmp=true
WorkingDirectory=$APP
ExecStart=$APP/.venv/bin/python $APP/bot.py
Restart=always
RestartPreventExitStatus=2
RestartSec=10
Environment=PYTHONUTF8=1
Environment=PYTHONUNBUFFERED=1
Environment=NEWSBOT_INTELLIGENCE_DB=$APP/intelligence.db

[Install]
WantedBy=multi-user.target
UNIT
"$APP/.venv/bin/python" -m py_compile "$APP"/*.py
# Bot ghi state/log/DB trong thư mục ứng dụng: giao toàn bộ cho user bot (kể cả file cũ do root tạo).
chown -R "$BOT_USER:$BOT_USER" "$APP"
chmod 750 "$APP"
systemctl daemon-reload
systemctl enable --now 3x-bot
sleep 6
if systemctl is-active --quiet 3x-bot; then
  echo ""
  echo "================================================="
  echo "  XONG! Bot 3X dang chay 24/7 tren may chu."
  echo "  Mo Telegram de kiem tra."
  echo "================================================="
  journalctl -u 3x-bot -n 5 --no-pager
else
  echo "LOI: bot chua chay duoc. Nhat ky:"
  journalctl -u 3x-bot -n 30 --no-pager
  exit 1
fi
