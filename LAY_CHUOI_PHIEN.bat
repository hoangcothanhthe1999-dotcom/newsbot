@echo off
chcp 65001 >nul
echo === LAY CHUOI PHIEN TAI KHOAN TELEGRAM PHU ===
python -m pip install -q telethon==1.46.0
python tg_reader.py --string
echo.
echo Xong. CANH BAO: TUYET DOI KHONG dan chuoi phien vao chat, Telegram, Zalo, email
echo hay gui cho bat ky ai (ke ca Quan ly / AI). Ai co chuoi nay la dieu khien duoc
echo TOAN BO tai khoan Telegram phu.
echo Hien KHONG co workflow GitHub nao dung TG_SESSION: chuoi phien chi can khi chay
echo Telethon tren may cua chinh ban (dien TG_SESSION=... vao file .env). Neu sau nay
echo can GitHub Secrets thi TU BAN dan vao Settings ^> Secrets ^> TG_SESSION.
pause
