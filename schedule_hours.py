"""Mốc giờ VN dùng chung (một nguồn duy nhất): bot, báo cáo, script soát đều đọc ở đây, không tự ghi số 16/20/21.

Từ 23/12 bot chạy 24/24: 06:00–21:00 gửi tin ngay; 21:00–06:00 chỉ quét và gom vào hàng đợi đêm.
Tổng hợp cuối ngày, tổng kết sức khỏe và báo cáo hằng ngày đều chốt tại NIGHT_START_HOUR.
daily-report.yml chạy cron theo giờ UTC nên phải khớp: xem tests/test_schedule_hours.py.
"""
NIGHT_START_HOUR = 21      # bắt đầu khung đêm và chốt ngày báo cáo
NIGHT_END_HOUR = 6         # xả hàng đợi đêm
UTC_OFFSET_HOURS = 7       # giờ VN = UTC+7 (không đổi giờ mùa hè)
