# Đưa bot 3X lên máy chủ (VPS Ubuntu). Chạy bằng file DUA_LEN_MAY_CHU.bat
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
Write-Host "=== DUA BOT 3X LEN MAY CHU (VPS) ===" -ForegroundColor Cyan

if (-not (Get-Command ssh -ErrorAction SilentlyContinue) -or -not (Get-Command scp -ErrorAction SilentlyContinue)) {
  Write-Host "Windows chua co OpenSSH. Vao Settings > Apps > Optional features > Add 'OpenSSH Client' roi chay lai." -ForegroundColor Red
  Read-Host "Nhan Enter de thoat"; exit 1
}
# Bot đang chạy trên máy tính? (2 nơi cùng chạy sẽ xung đột, tin bị gửi trùng)
try { $l = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 47391); $l.Start(); $l.Stop() }
catch {
  Write-Host "Bot dang chay tren may tinh nay. Hay DONG cua so den cua bot truoc, roi chay lai file nay." -ForegroundColor Yellow
  Read-Host "Nhan Enter de thoat"; exit 1
}
if (-not (Test-Path ".env")) { Write-Host "Khong thay file .env (token). Chay run_windows.bat mot lan truoc." -ForegroundColor Red; Read-Host; exit 1 }

# Bot tren VPS va workflow NewsBot tren GitHub Actions KHONG duoc chay cung luc
# (tin gui trung + Telegram bao loi 409 Conflict). Bat buoc xac nhan da tat workflow.
Write-Host ""
Write-Host "CANH BAO: Truoc khi chay bot tren may chu, phai TAT workflow NewsBot tren GitHub:" -ForegroundColor Yellow
Write-Host "  GitHub > repo newsbot > Actions > NewsBot > nut '...' > Disable workflow" -ForegroundColor Yellow
Write-Host "  Neu khong, hai noi cung chay se gui tin trung va Telegram bao loi 409." -ForegroundColor Yellow
$confirm = Read-Host "Da TAT workflow NewsBot tren GitHub Actions chua? Go CO de tiep tuc"
if ($confirm -ne "CO") { Write-Host "Da huy. Tat workflow NewsBot tren GitHub roi chay lai file nay." -ForegroundColor Red; Read-Host "Nhan Enter de thoat"; exit 1 }

$ip = Read-Host "Nhap dia chi IP may chu (vd 103.12.34.56)"
$user = Read-Host "Ten dang nhap (Enter = root)"
if (-not $user) { $user = "root" }
$port = Read-Host "Cong SSH (Enter = 22)"
if (-not $port) { $port = "22" }

$tmp = Join-Path $env:TEMP "3x_upload"
$pkg = Join-Path $env:TEMP "3x_upload.tgz"
# Goi tam chua .env va phien Telegram: luon xoa ban tren may tinh khi ket thuc (ke ca khi loi).
function Remove-LocalUpload {
  Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
  Remove-Item $pkg -Force -ErrorAction SilentlyContinue
}
try {
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
New-Item -ItemType Directory -Path $tmp | Out-Null
Get-ChildItem -File -Filter "*.py" | Where-Object { $_.Name -notlike "test_*.py" } | ForEach-Object {
  Copy-Item $_.FullName $tmp
}
foreach ($f in @("requirements.txt","constraints.txt","README.md",".env","state.json","3x_reader.session")) {
  if (Test-Path $f) { Copy-Item $f $tmp }
}
Copy-Item "scripts" $tmp -Recurse -ErrorAction SilentlyContinue
Copy-Item "assets" $tmp -Recurse -ErrorAction SilentlyContinue
Copy-Item "deploy" $tmp -Recurse
if (Test-Path $pkg) { Remove-Item $pkg -Force }
& tar -czf $pkg -C $tmp .
if ($LASTEXITCODE -ne 0) { Write-Host "Khong dong goi duoc file." -ForegroundColor Red; Read-Host; exit 1 }
Write-Host "Goi y: dung khoa SSH (ssh-keygen + authorized_keys) thay mat khau, va tat dang nhap bang mat khau tren may chu." -ForegroundColor DarkGray
# Xac minh may chu (chong gia mao): lan dau ket noi phai doi chieu dau van tay khoa may chu, khong tu tin.
$hostKey = if ($port -eq "22") { $ip } else { "[$ip]:$port" }
$knownHosts = Join-Path $HOME ".ssh\known_hosts"
$oldEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"   # PowerShell 5.1: lenh native ghi stderr + 2>$null se nem loi neu de "Stop"
try {
  & ssh-keygen -F $hostKey 2>$null | Out-Null
  $known = ($LASTEXITCODE -eq 0)
  if (-not $known) {
    $scan = & ssh-keyscan -p $port $ip 2>$null | Where-Object { $_ -and -not $_.StartsWith("#") }
    if (-not $scan) {
      Write-Host "Khong lay duoc khoa may chu (kiem tra IP/cong SSH roi chay lai)." -ForegroundColor Red
      Read-Host "Nhan Enter de thoat"; exit 1
    }
    $scanFile = Join-Path $env:TEMP "3x_hostkey.txt"
    try {
      Set-Content -Path $scanFile -Value $scan -Encoding ASCII
      Write-Host "`nDau van tay khoa may chu ${hostKey}:" -ForegroundColor Yellow
      & ssh-keygen -lf $scanFile
      Write-Host "Doi chieu voi dau van tay tren bang dieu khien nha cung cap VPS (hoac chay ssh-keygen -lf tren may chu)." -ForegroundColor Yellow
      $ok = Read-Host "Dau van tay KHOP? Go CO de tin may chu nay"
      if ($ok -ne "CO") { Write-Host "Da huy." -ForegroundColor Red; Read-Host "Nhan Enter de thoat"; exit 1 }
      $sshDir = Split-Path -Parent $knownHosts
      if (-not (Test-Path $sshDir)) { New-Item -ItemType Directory -Path $sshDir | Out-Null }
      Add-Content -Path $knownHosts -Value $scan -Encoding ASCII   # dung dung khoa vua doi chieu, khong quet lai
    } finally {
      Remove-Item $scanFile -Force -ErrorAction SilentlyContinue
    }
  }
} finally {
  $ErrorActionPreference = $oldEap
}
$ErrorActionPreference = "Stop"
# Goi chua .env va phien Telegram: tao san tep dich quyen 600 (tu choi neu ten da bi user khac chiem) roi moi scp.
Write-Host "`n[0/2] Chuan bi cho nhan tren may chu... (nhap MAT KHAU may chu khi duoc hoi)" -ForegroundColor Cyan
$prep = 'umask 077 && rm -f /tmp/3x_upload.tgz && (set -C; : > /tmp/3x_upload.tgz)'
& ssh -o StrictHostKeyChecking=yes -p $port "${user}@${ip}" $prep
if ($LASTEXITCODE -ne 0) { Write-Host "Khong chuan bi duoc tep nhan tren may chu. Kiem tra IP / mat khau." -ForegroundColor Red; Read-Host; exit 1 }
Push-Location $env:TEMP

$opts = @("-o", "StrictHostKeyChecking=yes", "-P", $port)
Write-Host "`n[1/2] Dang tai bot len may chu... (nhap MAT KHAU may chu khi duoc hoi - go se khong hien chu, cu go roi Enter)" -ForegroundColor Cyan
& scp @opts "3x_upload.tgz" "${user}@${ip}:/tmp/3x_upload.tgz"
Pop-Location
if ($LASTEXITCODE -ne 0) { Write-Host "Tai len that bai. Kiem tra IP / mat khau." -ForegroundColor Red; Read-Host; exit 1 }

Write-Host "`n[2/2] Dang cai dat tren may chu (2-4 phut)... (nhap MAT KHAU lan nua)" -ForegroundColor Cyan
# Nhay don: PowerShell khong thay $rc; may chu luon xoa /tmp/3x_upload* (ca khi cai loi).
$cmd = 'rm -rf /tmp/3x_upload && mkdir -m 700 /tmp/3x_upload && tar -xzf /tmp/3x_upload.tgz -C /tmp/3x_upload && bash /tmp/3x_upload/deploy/install_server.sh; rc=$?; rm -rf /tmp/3x_upload /tmp/3x_upload.tgz; exit $rc'
& ssh -o StrictHostKeyChecking=yes -p $port "${user}@${ip}" $cmd
if ($LASTEXITCODE -eq 0) {
  Set-Content -Path "deploy\may_chu.txt" -Value "$user@$ip port $port" -Encoding UTF8
  Write-Host "`nHOAN TAT! Bot 3X da chay 24/7 tren may chu. Ban co the tat may tinh." -ForegroundColor Green
  Write-Host "KHONG chay run_windows.bat nua va GIU workflow NewsBot tren GitHub o trang thai Disable (se bi trung voi may chu)." -ForegroundColor Yellow
} else {
  Write-Host "`nCai dat gap loi - chup man hinh gui lai de duoc ho tro." -ForegroundColor Red
}
} finally {
  Remove-LocalUpload
}
Read-Host "Nhan Enter de dong"
