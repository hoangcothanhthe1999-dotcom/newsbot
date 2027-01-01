"""
Danh sách CHỦ ĐỀ và NGUỒN BÁO.
Bạn có thể tự thêm / bớt nguồn ở đây (chỉ cần dán link RSS vào danh sách "feeds").

- feeds  : link RSS trực tiếp của các báo chính thống
- gnews  : câu truy vấn Google News (tự động gom tin từ hàng trăm báo).
           Có thể dùng "site:tenmien.com" để lấy tin từ báo không có RSS.
- filter : (tuỳ chọn) chỉ giữ bài có chứa ít nhất 1 từ trong danh sách này
           (dùng cho chủ đề không có mục RSS riêng, ví dụ "Chiến sự").
"""

# Mỗi chủ đề lấy tin qua 2 ĐƯỜNG song song:
#   1) RSS trực tiếp của báo  (nhanh nhất)
#   2) Google News             (dự phòng: Google đã thu thập sẵn từ hàng trăm báo, kể cả
#                               báo chặn bot hoặc không có RSS – bot chỉ giữ báo chính thống)
# Nếu RSS của báo nào bị chặn/lỗi, bot tự thêm truy vấn "site:tenbao.com <hint>" để không sót tin.

TOPICS = {
    "campuchia": {
        "name": "🇰🇭 Campuchia: chính trị – quân sự – ngoại giao – kinh tế",
        # Nguồn chuyên về Campuchia: lấy HẾT, để AI lọc đúng 4 mảng (không lọc bằng chữ -> không sót)
        "feeds": ["px:docho", "src:https://www.freshnewsasia.com/", "src:https://freshnews.com.kh/",
                  "src:https://www.dap-news.com/", "src:https://www.kampucheathmey.com/", "src:https://en.kampucheathmey.com/",
                  "src:https://thmeythmey.com/",
                  "src:https://www.postkhmer.com/", "src:https://www.cnc.com.kh/",
                  "src:https://www.khmertimeskh.com/",
                  "src:https://cambodianess.com/", "src:https://cambojanews.com/",
                  "src:https://www.cc-times.com/", "src:https://jianhuadaily.com/"],
        # Báo chung (VN, quốc tế) và đối tác phát triển: chỉ lấy bài có nhắc tới Campuchia
        # 31/12/2026: đã kiểm chứng robots=True và RSS thật cho ASPIRE-AT (MAFF+IFAD), CamboDHRRA và Grow Asia (dự án SEEDS);
        # ifad.org trả HTTP 403 và asiadhrra.org robots 403 nên phủ qua truy vấn Google News ở gnews_en.
        "filtered_feeds": ["https://www.bangkokpost.com/rss/data/topstories.xml",
                           "https://www.straitstimes.com/news/asia/rss.xml",
                           "https://aspirekh.org/feed/",
                           "https://cambodhrra.org/feed/",
                           "https://www.growasia.org/blog-feed.xml"],
        "filter": ["Campuchia", "Cam-pu-chia", "Cambodia", "Cambodian", "Khmer", "Phnom Penh", "Hun Manet",
                   "Hun Sen", "Funan Techo", "Ream", "Preah Vihear", "Siem Reap", "กัมพูชา", "เขมร", "ฮุน มาเนต",
                   "ฮุน เซน", "柬埔寨", "柬国", "洪玛奈", "洪森", "金边", "កម្ពុជា",
                   "캄보디아", "캄보디아 대사", "김창룡", "온라인 스캠", "온라인 사기",
                   # Bổ sung 08/12/2026: tên lãnh đạo/dự án bằng Khmer, Thái, Trung để cổng từ khóa không loại nhầm tin không ghi chữ "Campuchia"
                   "ហ៊ុន ម៉ាណែត", "ហ៊ុន សែន", "សម្តេចតេជោ", "សម្ដេចតេជោ", "ហ្វូណនតេជោ", "ហ្វូណន តេជោ", "ព្រះវិហារ",
                   "ฟูนัน เตโช", "泰柬", "柬泰", "扶南",
                   # Bổ sung Project 220: thực thể kinh tế/tài chính/đầu tư đặc thù Campuchia
                   "Sihanoukville", "Bavet", "Poipet", "Bakong", "Cambodian Riel", "SEZ", "SEZs",
                   "Qualified Investment Project", "Qualified Investment Projects", "Kampot Special Economic Zone",
                   "ក្រុមប្រឹក្សាអភិវឌ្ឍន៍កម្ពុជា", "ធនាគារជាតិនៃកម្ពុជា", "គយ និងរដ្ឋាករកម្ពុជា",
                   "ក្រសួងសេដ្ឋកិច្ច និងហិរញ្ញវត្ថុ", "វិទ្យាស្ថានជាតិស្ថិតិ", "តំបន់សេដ្ឋកិច្ចពិសេស",
                   # Bổ sung R&D-01: địa danh và định chế kinh tế tiếng Khmer để không lọc nhầm kênh báo chí Khmer
                   "ភ្នំពេញ", "ព្រះសីហនុ", "បាវិត", "ប៉ោយប៉ែត", "រៀល", "បាគង",
                   "ធនាគារអភិវឌ្ឍន៍អាស៊ី", "ធនាគារពិភពលោក"],
        "gnews": [],
        "gnews_en": ["site:mfaic.gov.kh", "site:thaigov.go.th Cambodia", "site:khmertimeskh.com", "site:kiripost.com", "site:misti.gov.kh", "site:phnompenhpost.com", "site:freshnewsasia.com", "site:freshnews.com.kh", "Cambodia site:asean.org", "Cambodia site:nationthailand.com", "Cambodia site:en.thairath.co.th", "site:en.kampucheathmey.com", "Cambodia site:thestar.com.my", "Cambodia site:scmp.com", "Cambodia site:en.yna.co.kr", "Cambodia site:english.news.cn", "Cambodia site:adb.org", "Cambodia politics", "Cambodia military", "Cambodia royal decree", "Cambodia sub-decree", "Cambodia appoints minister", "Cambodia military appointment general", "Cambodia cabinet reshuffle", "Thailand army chief reshuffle", "Thai military reshuffle", "Cambodia Thailand border", "Hun Manet", "site:afp.com Cambodia", "Cambodia site:eng.mod.gov.cn", "Cambodia site:mea.gov.in", "Cambodia site:mid.ru", "Cambodia site:consilium.europa.eu", "Cambodia site:eeas.europa.eu", "Cambodia site:mofa.gov.sg",
                     "Hun Sen", "Cambodia economy", "Cambodia foreign minister", "Cambodia China", "Ream naval base",
                     "Thailand Cambodia ceasefire", "ASEAN observers Cambodia Thailand", "Thai army Cambodia",
                     "Cambodia Thailand mediation Malaysia", "ADB Cambodia", "ADB Cambodia loan", "ADB Cambodia approved loan", "ADB Cambodia financing", "ADB Cambodia project funding", "ADB Cambodia disbursement", "Asian Development Bank Cambodia concessional loan", "Siem Reap ADB road financing", "Siem Reap ring road ADB", "Cambodia AIIB co-financing", "World Bank Cambodia financing", "World Bank Cambodia approved loan grant", "World Bank Cambodia economic outlook", "World Bank Cambodia economic update", "World Bank Cambodia GDP growth forecast", "Cambodia World Bank jobs report", "Cambodia World Bank poverty report", "JICA Cambodia grant project",
                     "Cambodia trade customs", "Cambodia monthly trade statistics", "Cambodia total trade exports imports", "Cambodia merchandise trade statistics", "GDCE Cambodia November trade", "Cambodia customs export import data", "Cambodia scam centers", "Cambodia human trafficking report", "Cambodia Tier 3 trafficking", "Cambodia sanctions Treasury", "US State Department Cambodia", "Cambodia cyber scam crackdown", "Cambodia European Union", "Cambodia UN human rights", "Cambodia FATF", "ADB approves Cambodia", "ADB Cambodia grant", "Cambodia development assistance aid", "Cambodia (site:state.gov OR site:treasury.gov OR site:justice.gov OR site:fincen.gov OR site:usembassy.gov OR site:whitehouse.gov OR site:congress.gov)", "Cambodia (site:un.org OR site:ohchr.org OR site:unodc.org OR site:icj-cij.org OR site:interpol.int OR site:fatf-gafi.org)", "Cambodia (site:adb.org OR site:imf.org OR site:worldbank.org OR site:aiib.org)", "Cambodia (site:eeas.europa.eu OR site:europa.eu OR site:europarl.europa.eu OR site:gov.uk OR site:diplomatie.gouv.fr OR site:auswaertiges-amt.de)", "Cambodia (site:bangkokpost.com OR site:khaosodenglish.com OR site:thaipbsworld.com OR site:thethaiger.com OR site:thaienquirer.com OR site:pattayamail.com)", "Cambodia (site:asia.nikkei.com OR site:thediplomat.com OR site:scmp.com OR site:channelnewsasia.com OR site:straitstimes.com OR site:aljazeera.com)", "Cambodia (site:reuters.com OR site:apnews.com OR site:bbc.com OR site:voanews.com OR site:rfa.org OR site:southeastasiaglobe.com)", "Cambodia (site:nytimes.com OR site:washingtonpost.com OR site:wsj.com OR site:cnn.com OR site:npr.org OR site:bloomberg.com)", "Cambodia (site:politico.com OR site:axios.com OR site:thehill.com OR site:cbsnews.com OR site:nbcnews.com OR site:foxnews.com OR site:usatoday.com)", "Cambodia (site:chinadaily.com.cn OR site:globaltimes.cn OR site:cgtn.com OR site:xinhuanet.com OR site:news.cn OR site:ecns.cn OR site:peopledaily.com.cn)", "Cambodia (site:cambodianess.com OR site:cambojanews.com OR site:kiripost.com OR site:cambodiadaily.com OR site:vodhotnews.com OR site:voakhmer.com)", "Cambodia (site:fmprc.gov.cn OR site:gov.cn OR site:mofa.go.jp OR site:go.jp OR site:mofa.go.kr OR site:dfat.gov.au OR site:mea.gov.in OR site:kln.gov.my OR site:mfa.gov.sg OR site:mfa.go.th OR site:thaigov.go.th OR site:mofa.gov.vn)", "Thailand Cambodia security (site:rta.mi.th OR site:dsi.go.th)", "Thailand Cambodia trade (site:moc.go.th OR site:mof.go.th)", "Cambodia (site:mosvy.gov.kh OR site:mowa.gov.kh OR site:inspection.gov.kh OR site:ncdm.gov.kh OR site:mcs.gov.kh)", "Cambodia human trafficking victims rehabilitation (site:mosvy.gov.kh OR site:ncct.gov.kh)", "Cambodia displaced people border (site:ncdm.gov.kh OR site:interior.gov.kh OR site:pressocm.gov.kh)", "Thailand Cambodia border security (site:moi.go.th OR site:isoc.go.th OR site:rta.mi.th OR site:dsi.go.th)", "Cambodia water resources Mekong (site:mowram.gov.kh)", "Cambodia anti-drug trafficking (site:nacd.gov.kh)", "Thailand Cambodia border national security (site:nsc.go.th)", "Thailand Cambodia money laundering scam centers (site:amlo.go.th)", "AMLO Thailand Cambodia", "Cambodia (site:phnompenhpost.com)", "Cambodia site:pm.gc.ca", "site:senate.gov.kh OR site:ccc.gov.kh OR site:misti.gov.kh", "Cambodia (site:mod.go.th OR site:customs.go.th)", "Cambodia site:elysee.fr", "Cambodia site:francophonie.org", "Cambodia site:data.mef.gov.kh", "Cambodia (site:nbc.gov.kh OR site:nis.gov.kh)", "National Bank of Cambodia", "Cambodia (site:cdc.gov.kh OR site:moc.gov.kh OR site:customs.gov.kh)", "Cambodia site:imf.org", "International Monetary Fund Cambodia", "Cambodia IMF", "Cambodia site:worldbank.org", "Cambodia site:aiib.org", "Cambodia FDI investment project CDC approved", "Cambodia inflation GDP public debt exchange rate",
                     "Cambodia exiled opposition", "Khmer Movement for Democracy OR Sam Rainsy", "Cambodia Candlelight Party", "Khmer Kampuchea Krom Federation",
                     "Cambodia ethnic Vietnamese", "Cambodia immigration foreigners nationality law",
                     "Cambodian People's Party central committee", "Cambodia commune election 2027",
                     "Cambodia fuel imports supply", "Cambodia petroleum reserves",
                     "Cambodia site:ifad.org", "Cambodia IFAD SEEDS"],
        "gnews_th": ["กัมพูชา", "กัมพูชา (site:mod.go.th OR site:customs.go.th)", "ADB กัมพูชา เงินกู้", "กัมพูชา เงินทุน ADB", "กัมพูชา สินเชื่อโครงสร้างพื้นฐาน", "ชายแดนไทยกัมพูชา", "ฮุน มาเนต", "ฮุน เซน", "ทหารกัมพูชา", "หยุดยิง กัมพูชา",
                     "GBC RBC JBC กัมพูชา", "กองทัพภาคที่ 2 กัมพูชา", "ช่องบก ด่านชายแดน", "ทุ่นระเบิด ชายแดน", "โผทหาร", "แต่งตั้ง ผบ.ทบ.", "โยกย้ายนายพล",
                     "กัมพูชา (site:thairath.co.th OR site:matichon.co.th OR site:khaosod.co.th OR site:thaipbs.or.th OR site:dailynews.co.th OR site:bangkokbiznews.com)",
                     "อธิปไตย ชายแดน กัมพูชา (site:khaosod.co.th OR site:thairath.co.th OR site:matichon.co.th)",
                     "กัมพูชา (site:posttoday.com OR site:prachachat.net OR site:thansettakij.com OR site:tnnthailand.com OR site:mgronline.com OR site:komchadluek.net OR site:news1live.com)", "ชายแดนไทยกัมพูชา (site:rta.mi.th OR site:dsi.go.th)", "การค้าไทยกัมพูชา (site:moc.go.th OR site:mof.go.th)", "ชายแดนไทยกัมพูชา (site:moi.go.th OR site:isoc.go.th OR site:rta.mi.th)", "การค้ามนุษย์ กัมพูชา (site:mosvy.gov.kh OR site:ncct.gov.kh)", "Thailand Cambodia border national security (site:nsc.go.th)", "Thailand Cambodia money laundering scam centers (site:amlo.go.th)", "ปปง. กัมพูชา", "Cambodia water resources Mekong (site:mowram.gov.kh)", "Cambodia anti-drug trafficking (site:nacd.gov.kh)", "Cambodia (site:kiripost.com)" ],
        "gnews_zh": ["柬埔寨 亚行 贷款", "柬埔寨 亚洲开发银行 融资", "柬埔寨", "洪玛奈", "洪森", "柬泰边境", "柬埔寨 经济", "柬埔寨 反对派", "柬埔寨 移民 国籍", "柬埔寨人民党 选举", "柬埔寨 燃油 进口 储备",
                     "柬埔寨 (site:xinhuanet.com OR site:news.cn OR site:globaltimes.cn OR site:zaobao.com.sg OR site:cctv.com)", "柬埔寨 (site:people.com.cn OR site:chinadaily.com.cn OR site:cgtn.com OR site:thepaper.cn OR site:guancha.cn OR site:caixin.com)"],
        "ai_desc": "tin CẤP QUỐC GIA về chính trị, quân sự – quốc phòng – an ninh biên giới (Campuchia–Thái Lan, "
                   " gồm ngừng bắn, GBC/RBC/JBC, ASEAN, nước thứ ba), ngoại giao, kinh tế – "
                   "tài chính – thương mại, vốn vay và viện trợ quốc tế, thuế, hải quan của Campuchia (kể cả quan hệ với Thái Lan, Việt Nam, Trung Quốc, Mỹ…); báo cáo, xếp hạng, trừng phạt, cáo buộc của nước ngoài hoặc tổ chức quốc tế (Mỹ, EU, LHQ, FATF…) nhắm vào Campuchia; khoản viện trợ, vốn vay, tài trợ mới của nước ngoài và tổ chức quốc tế (ADB, Ngân hàng Thế giới, Nhật, Trung Quốc, EU…) cho Campuchia; tội phạm lừa đảo trực tuyến và buôn người khi thành vấn đề quốc tế (trừng phạt, xếp hạng, họp quốc tế, phản ứng chính phủ); không lấy truy quét, bắt giữ thường ngày. "
                   "LUÔN GIỮ: tin có lãnh đạo cấp cao (Quốc vương, Thủ tướng Hun Manet, Samdech Hun Sen, Phó Thủ tướng, Chủ tịch Thượng viện / Quốc hội, Tổng tư lệnh quân đội) phát biểu, quyết định, chỉ đạo, ký kết, gặp gỡ hoặc đi thăm CÓ NỘI DUNG THỰC CHẤT; cả Bộ trưởng Campuchia phát biểu hoặc tuyên bố có nội dung thực chất, kể cả khi diễn ra ở hội chợ, khai mạc, hội nghị. KHÔNG giữ chỉ vì lãnh đạo được nhắc tên hoặc dự lễ: nghi lễ, tưởng niệm, gặp xã giao, chúc mừng hoặc phát biểu nghi lễ không có nội dung thực chất => KHÔNG. "
                   "LUÔN GIỮ THÊM các chủ đề lớn về quan hệ Việt Nam–Campuchia (Boss quan tâm, nguồn Campuchia và nước ngoài): (1) hợp tác kinh tế, thương mại, kim ngạch, xuất nhập khẩu, đầu tư song phương; (2) chính trị – ngoại giao cấp cao: thăm cấp nhà nước, hội đàm, tuyên bố chung, ký kết hiệp định, cơ chế hợp tác. "
                   "LUÔN GIỮ THÊM (1) VĂN BẢN CHÍNH THỨC cấp quốc gia của Campuchia: sắc lệnh hoàng gia (ព្រះរាជក្រឹត្យ, royal decree), "
                   "nghị định phụ (អនុក្រឹត្យ, sub-decree), quyết định hoặc chỉ thị của Thủ tướng / Chính phủ về quốc phòng, biên giới, "
                   "ngân sách, thuế, hải quan, đầu tư, luật; (2) NHÂN SỰ CẤP CAO: bổ nhiệm, bãi nhiệm, thăng cấp, điều động, "
                   "cải tổ nội các hoặc quân đội gồm bộ trưởng, quốc vụ khanh, Tổng tư lệnh và tư lệnh các quân binh chủng, tướng lĩnh, "
                   "đại sứ, thống đốc ngân hàng trung ương, tỉnh trưởng của Campuchia; và thay đổi nhân sự quân đội Thái Lan "
                   "(Tổng tư lệnh, tư lệnh lục quân, bộ trưởng quốc phòng, tư lệnh vùng, danh sách thuyên chuyển tướng lĩnh). "
                   "LUÔN GIỮ THÊM (Boss 24/12): hoạt động của đối lập Campuchia trong và ngoài nước (kể cả tổ chức lưu vong); người gốc Việt, di trú, nhập cư và quốc tịch ở Campuchia; nội bộ Đảng Nhân dân Campuchia (CPP) và bầu cử hội đồng xã 2027; nhập khẩu, dự trữ và nguồn cung xăng dầu của Campuchia. "
                   "LOẠI: tin xã hội / địa phương (dọn vệ sinh phường xã, lễ hội, triển lãm du học, giáo dục, y tế "
                   "thường ngày, vắc-xin, bệnh viện, sức khỏe), tai nạn giao thông, cháy nổ, trọng án dân sự, thời tiết, thể thao, giải trí, "
                   "văn hoá, nghệ thuật, sách/kỷ niệm lịch sử thông thường, quảng bá du lịch, ẩm thực, tin môi trường đời sống nhỏ lẻ, từ thiện cá nhân/địa phương, nghi lễ tôn giáo thông thường, quảng bá doanh nghiệp, hội thảo hoặc "
                   "ký kết hợp tác nhỏ của công ty, bài bình luận chung chung, ma túy và tội phạm cấp tỉnh, quyết định hành chính hoặc nhân sự cấp thấp (xã, huyện, trường học, bệnh viện, doanh nghiệp), thông báo nộp thuế / khai thuế hàng tháng định kỳ, mọi tin về Việt Nam không liên quan Campuchia (KHÔNG loại mọi tin Việt Nam–Campuchia do báo Campuchia hoặc nước ngoài đưa: biên giới, an ninh, kinh tế, thương mại, đầu tư, ngoại giao – chính trị; Boss chỉ loại báo tiếng Việt). "
                   "NGOẠI LỆ ĐỊA PHƯƠNG & CHIẾN LƯỢC: GIỮ các dự án quy mô lớn ở địa phương (đặc biệt là FDI lớn), chính sách tài nguyên/nguồn nước Mekong, dự án năng lượng/khí hậu, viện trợ quốc tế và các vấn đề môi trường có tác động chiến lược",
        "hint": "Campuchia",
    },
    # Nhóm ĐỘC LẬP (Boss 22.11.26): mua bán vũ khí, viện trợ quân sự, hợp tác quốc phòng của các nước lớn với nước
    # có tranh chấp / căng thẳng an ninh khu vực (ưu tiên Thái Lan, Campuchia). KHÔNG bắt buộc nhắc Campuchia.
    # Chat nào đã bật chủ đề "campuchia" sẽ tự nhận thêm nhóm này (bot.py: eff_topics), không sửa state.json.
    "vukhi": {
        "name": "🛡️ Vũ khí – viện trợ quân sự – hợp tác quốc phòng (Thái Lan, Campuchia, khu vực)",
        "feeds": [],
        "gnews_en": ["Thailand HIMARS", "Thailand US arms deal", "Thailand military procurement", "Thailand weapons purchase",
                     "Thailand defense cooperation", "Thailand military aid", "Thailand China arms deal",
                     "Thailand China military equipment", "Thailand fighter jet purchase", "Thailand Gripen F-16 F-35",
                     "Cambodia defense procurement", "Cambodia military assistance", "Cambodia China weapons military equipment",
                     "ASEAN arms transfers", "ASEAN regional defense cooperation", "DSCA possible sale Thailand",
                     "Thailand (site:whitehouse.gov OR site:state.gov OR site:defense.gov OR site:war.gov OR site:dsca.mil OR site:usembassy.gov)",
                     "Asia arms deal Thailand Philippines Indonesia (site:whitehouse.gov OR site:state.gov OR site:dsca.mil)",
                     "Thailand (arms OR weapons OR HIMARS OR procurement OR military) (site:reuters.com OR site:apnews.com OR site:asia.nikkei.com OR site:bangkokpost.com OR site:nationthailand.com)",
                     "Cambodia (arms OR weapons OR procurement OR military aid) (site:reuters.com OR site:apnews.com OR site:asia.nikkei.com OR site:khmertimeskh.com OR site:phnompenhpost.com)"],
        "gnews_th": ["ฮิมาร์ส กองทัพไทย", "ไทย ซื้ออาวุธ สหรัฐ", "จัดซื้ออาวุธ กองทัพไทย", "ไทย จีน ซื้ออาวุธ ยุทโธปกรณ์",
                     "ความร่วมมือด้านกลาโหม ไทย สหรัฐ", "จัดซื้อ เครื่องบินขับไล่ กองทัพอากาศ", "กระทรวงกลาโหม จัดซื้อ ยุทโธปกรณ์",
                     "กัมพูชา จัดซื้ออาวุธ ยุทโธปกรณ์"],
        "gnews_zh": ["泰国 军购", "泰国 美国 海马斯", "泰国 购买 武器", "中国 泰国 军事 装备 合作", "柬埔寨 军购 武器 装备",
                     "东盟 军售 国防合作"],
        "ai_desc": "mua bán, cung cấp, chuyển giao vũ khí và trang bị quân sự (hợp đồng, phê duyệt DSCA, bàn giao); viện trợ / tín dụng / "
                   "tài trợ quân sự; tập trận, huấn luyện, chia sẻ tình báo, hỗ trợ hậu cần; hiện đại hóa quân đội; xây dựng, mở rộng căn cứ và "
                   "hạ tầng quân sự có ý nghĩa chiến lược; tuyên bố, thỏa thuận quốc phòng cấp cao – của các nước lớn (Mỹ, Trung Quốc, Nga, Nhật, "
                   "EU…) hoặc đối tác khác với Thái Lan, Campuchia và các quốc gia liên quan đến tranh chấp, căng thẳng an ninh khu vực "
                   "(Mỹ – Thái Lan, Trung Quốc – Thái Lan, đối tác khác – Thái Lan, hoạt động tương tự với Campuchia). Tin về Philippines, Indonesia "
                   "hoặc nước ASEAN khác CHỈ GIỮ khi có ý nghĩa an ninh, quốc phòng, chiến lược cụ thể với khu vực. "
                   "KHÔNG cần nhắc Campuchia mới được giữ: Mỹ bán HIMARS cho Thái Lan, Trung Quốc cung cấp xe tăng / tên lửa / máy bay cho Thái Lan, "
                   "Thái Lan ký mua radar / tên lửa / máy bay chiến đấu đều GIỮ. Bài tổng hợp nhiều thỏa thuận (vd bản tin Nhà Trắng) GIỮ nếu "
                   "có mục mua bán vũ khí / hợp tác quốc phòng với Thái Lan hoặc nước trong khu vực. "
                   "LOẠI: quảng bá doanh nghiệp hoặc sản phẩm thương mại thông thường, tin cổ phiếu / triển lãm / game / đồ chơi, bình luận "
                   "chung chung, tin quốc phòng không liên quan khu vực Đông Nam Á",
        "hint": "Thailand",
    },
    # Nhóm ĐỘC LẬP: thay đổi quân sự của Thái Lan (không cần nhắc Campuchia).
    "quansu_thailan": {
        "name": "🪖 Quân sự Thái Lan: cải tổ, hiện đại hóa, năng lực tác chiến",
        "feeds": [],
        "gnews_en": ["Thai army restructuring", "Thailand military reform", "Royal Thai Army modernization",
                     "Royal Thai Navy submarine frigate", "Royal Thai Air Force Gripen fleet", "Thailand defense budget",
                     "Thailand defence white paper military strategy", "Thailand military deployment border base",
                     "Thailand electronic warfare drone program", "Thailand military exercise Cobra Gold",
                     "Thailand military conscription reform", "Thailand army doctrine combat capability",
                     "Thailand (army OR navy OR \"air force\" OR military) (site:mod.go.th OR site:thaigov.go.th OR site:rta.mi.th OR site:rtaf.mi.th OR site:navy.mi.th OR site:dsca.mil OR site:defense.gov)",
                     "Thailand (army OR military OR defence OR defense) (reform OR modernization OR deployment OR budget) (site:reuters.com OR site:apnews.com OR site:asia.nikkei.com OR site:bangkokpost.com OR site:nationthailand.com OR site:thediplomat.com)"],
        "gnews_th": ["ปฏิรูปกองทัพ", "กองทัพบก ปรับโครงสร้าง", "งบประมาณกลาโหม", "กองทัพเรือ เรือดำน้ำ", "กองทัพอากาศ กริเพน",
                     "กองทัพไทย ปรับกำลัง ชายแดน", "ยุทธศาสตร์ กองทัพไทย", "สงครามอิเล็กทรอนิกส์ โดรน กองทัพไทย", "กระทรวงกลาโหม แถลง"],
        "gnews_zh": ["泰国 军队 改革", "泰国 陆军 现代化", "泰国 国防预算", "泰国 海军 潜艇", "泰国 空军 战机", "泰军 边境 部署"],
        "ai_desc": "thay đổi quân sự của Thái Lan: cải tổ tổ chức quân đội, biên chế, quân khu, hệ thống chỉ huy; hiện đại hóa lục quân, hải quân, không quân "
                   "và lực lượng chuyên ngành; mua sắm, phát triển, thử nghiệm, đưa vào sử dụng vũ khí trang bị; chiến lược, học thuyết, phương án và năng lực tác chiến; "
                   "điều động, bố trí lực lượng, căn cứ, công trình, hệ thống phòng thủ; huấn luyện, diễn tập, hậu cần, trinh sát, tình báo, tác chiến điện tử; "
                   "ngân sách, chính sách, chương trình phát triển quốc phòng; hợp tác quân sự với Mỹ, Trung Quốc và đối tác khác; thay đổi năng lực tác chiến và "
                   "tương quan quân sự Thái Lan – Campuchia. KHÔNG cần nhắc Campuchia; không bỏ tin cải tổ, hiện đại hóa, điều chỉnh học thuyết chỉ vì chưa có xung đột trực tiếp. "
                   "Ưu tiên thay đổi có ý nghĩa chiến lược hoặc ảnh hưởng an ninh biên giới. Không suy diễn mua vũ khí là chuẩn bị tấn công; phân biệt tin đã xác nhận, "
                   "tuyên bố của các bên và đánh giá của giới phân tích. "
                   "LOẠI: quảng bá doanh nghiệp, chứng khoán, du lịch, thương mại thông thường, chính trị nội bộ Thái không liên quan quân đội, bình luận chung chung",
        "hint": "Thailand army",
    },
    # Nhóm ĐỘC LẬP: xung đột Campuchia – Thái Lan và an ninh khu vực liên quan.
    "anninh_khuvuc": {
        "name": "⚔️ An ninh khu vực: xung đột Campuchia – Thái Lan, ASEAN, Biển Đông",
        "feeds": [],
        "gnews_en": ["Thailand Cambodia border clash", "Thailand Cambodia ceasefire", "Thai Cambodian border dispute talks",
                     "Thailand Cambodia border landmine", "ASEAN observers Thailand Cambodia border", "Thailand Cambodia GBC RBC JBC",
                     "Thailand Cambodia border closure checkpoint", "Thai troops Cambodia border deployment",
                     "Southeast Asia security tensions South China Sea ASEAN",
                     "Thailand Cambodia (border OR ceasefire OR clash) (site:reuters.com OR site:apnews.com OR site:asia.nikkei.com OR site:bangkokpost.com OR site:nationthailand.com OR site:thediplomat.com)",
                     "Thailand Cambodia (site:mfa.go.th OR site:thaigov.go.th OR site:mod.go.th OR site:asean.org OR site:state.gov OR site:un.org)"],
        "gnews_th": ["ชายแดนไทยกัมพูชา ปะทะ", "หยุดยิง ไทย กัมพูชา", "ทุ่นระเบิด ชายแดนไทยกัมพูชา", "ผู้สังเกตการณ์อาเซียน ชายแดน",
                     "GBC RBC JBC ไทย กัมพูชา", "ปิดด่านชายแดน กัมพูชา", "กองทัพภาคที่ 2 ชายแดน"],
        "gnews_zh": ["泰柬边境 冲突", "泰国 柬埔寨 停火", "泰柬 边境 谈判", "东盟 观察员 泰柬", "南海 东南亚 安全 局势"],
        "ai_desc": "xung đột, giao tranh, đàm phán, ngừng bắn, đóng mở biên giới, bố trí quân, bom mìn giữa Campuchia và Thái Lan (gồm GBC/RBC/JBC, ASEAN quan sát viên, "
                   "nước thứ ba hòa giải) và các diễn biến an ninh khu vực (ASEAN, Biển Đông) có tác động trực tiếp tới hai nước. Phân biệt tin đã xác nhận, tuyên bố của "
                   "các bên và đánh giá của giới phân tích. LOẠI: thể thao, du lịch, thương mại thông thường, tin xã hội địa phương không liên quan an ninh",
        "hint": "Thailand Cambodia border",
    },
    # Đợt 1 (Boss 23.11.26): kinh tế, hạ tầng chiến lược, đối ngoại song phương của Campuchia.
    "hatang_chienluoc": {
        "name": "🏗️ Dự án chiến lược và hạ tầng Campuchia (Funan Techo, Ream, năng lượng, Mekong)",
        "feeds": [],
        "gnews_en": ["Funan Techo canal", "Ream naval base Cambodia", "Cambodia Mekong dam water Vietnam", "Cambodia Techo airport Siem Reap",
                     "Cambodia expressway railway project", "Cambodia power plant energy project", "Cambodia Belt and Road project",
                     "Cambodia port Sihanoukville investment", "Cambodia Vietnam Funan Techo canal",
                     "Phnom Penh Sihanoukville expressway progress", "Cambodia Siem Reap Angkor airport progress", "Cambodia Bavet expressway", "Funan Techo canal construction progress"],
        "gnews_zh": ["柬埔寨 扶南 运河", "柬埔寨 云壤 海军基地", "柬埔寨 基础设施 项目 中国"],
        "ai_desc": "dự án hạ tầng, năng lượng, cảng, sân bay, kênh đào, đập thủy điện, căn cứ ở quy mô quốc gia hoặc có ý nghĩa chiến lược của Campuchia "
                   "(Funan Techo, Ream, Mekong, nguồn nước, điện, cao tốc, đường sắt, cảng Sihanoukville), cùng các dự án quy mô lớn ở địa phương "
                   "(đặc biệt là dự án có vốn đầu tư nước ngoài / FDI lớn), và tác động tới Việt Nam, Thái Lan, Trung Quốc, "
                   "Mỹ; khoản vốn, hợp đồng, tiến độ, tranh cãi quốc tế về các dự án này. "
                   "LOẠI: khởi công hoặc khánh thành công trình nhỏ ở địa phương, quảng bá doanh nghiệp xây dựng, bất động sản dân dụng, tin giao thông thường ngày",
        "hint": "Cambodia infrastructure",
    },
    "kinhte_taichinh": {
        "name": "💰 Kinh tế vĩ mô và tài chính Campuchia (NBC, tỷ giá, nợ, thương mại, đầu tư)",
        "feeds": [],
        "gnews_en": ["Cambodia National Bank NBC", "Cambodia riel dollarization exchange rate", "Cambodia public debt", "Cambodia US tariffs",
                     "Cambodia garment exports", "Cambodia EU EBA trade preference", "Cambodia CDC investment approved", "Cambodia GDP growth forecast",
                     "Cambodia trade deficit exports", "Cambodia Bakong digital payment",
                     "Cambodia Vietnam bilateral trade", "Vietnam Cambodia trade turnover",
                     "Cambodia national budget law", "Cambodia foreign direct investment", "Cambodia FDI China Japan Korea investors",
                     "Cambodia economic cooperation agreement", "Cambodia free trade agreement", "Cambodia Pentagonal Strategy",
                     "Cambodia industrial development policy", "Cambodia Vision 2050 economy", "Cambodia economic diversification policy"],
        "gnews_zh": ["柬埔寨 经济 增长", "柬埔寨 外资 投资", "柬埔寨 出口 关税", "柬埔寨 国家预算", "中柬 经济合作", "柬埔寨 五角战略 经济发展"],
        "ai_desc": "kinh tế vĩ mô và tài chính cấp quốc gia của Campuchia: Ngân hàng Quốc gia (NBC), tỷ giá và đô la hóa, nợ công, ngân sách, chính sách thuế mới, "
                   "tăng trưởng GDP và dự báo, thương mại và xuất nhập khẩu, thuế quan của Mỹ, ưu đãi thương mại EBA của EU, "
                   "đầu tư nước ngoài lớn (FDI, nhà đầu tư Trung Quốc, Nhật, Hàn, Mỹ, EU, ASEAN — kể cả dự án FDI lớn ở địa phương), xếp hạng tín nhiệm, vốn vay và viện trợ, hệ thống thanh toán quốc gia; "
                   "hợp tác kinh tế, thương mại, hiệp định kinh tế giữa Campuchia với bất kỳ nước nào; chiến lược và chính sách phát triển kinh tế cấp quốc gia "
                   "(Chiến lược Ngũ giác, chính sách phát triển công nghiệp, Tầm nhìn 2050, đa dạng hóa kinh tế, luật ngân sách). "
                   "LOẠI: thông báo nộp hồ sơ khai thuế / thanh toán thuế hàng tháng định kỳ, hướng dẫn thủ tục hành chính thường ngày, giá hàng hóa hoặc nông sản nhỏ lẻ, bất động sản dân dụng, khuyến mãi, quảng bá ngân hàng hoặc doanh nghiệp thương mại, "
                   "bình luận chung chung",
        "hint": "Cambodia economy",
    },
    "doingoai_songphuong": {
        "name": "🤝 Đối ngoại song phương Campuchia (Trung Quốc, Mỹ, Việt Nam, Nhật, EU, ASEAN)",
        "feeds": [],
        "gnews_en": ["China Cambodia relations", "Cambodia United States relations", "Cambodia Japan cooperation", "Cambodia Vietnam relations visit",
                     "Cambodia Laos Vietnam development triangle", "Cambodia ASEAN summit", "Hun Manet visit", "Hun Manet meets",
                     "Cambodia European Union relations", "Cambodia Russia relations"],
        "gnews_zh": ["中柬 关系", "洪玛奈 访问 会见"],
        "ai_desc": "ngoại giao song phương và đa phương cấp cao của Campuchia: chuyến thăm, hội đàm, tuyên bố chung, ký kết hiệp định với Trung Quốc, Mỹ, "
                   "Việt Nam, Nhật, Hàn Quốc, EU, Nga, Ấn Độ, Thái Lan, Lào và ASEAN; vai trò của Campuchia trong ASEAN và Liên Hợp Quốc; "
                   "tuyên bố của Bộ Ngoại giao và Thủ tướng về quan hệ đối ngoại. "
                   "LOẠI: giao lưu văn hóa, du lịch, thể thao, học bổng, hợp tác giáo dục hoặc y tế nhỏ, lễ kỷ niệm thông thường, bình luận chung chung",
        "hint": "Cambodia diplomacy",
    },
}

# Metadata nhận diện các nhà xuất bản đã được xác minh/uy tín để phục vụ phân tích nguồn.
# Danh sách này TUYỆT ĐỐI KHÔNG được dùng để chặn hoặc loại bài viết.
TRUSTED_DOMAINS = [
    # Quốc tế
    "bbc.com", "bbc.co.uk", "rfi.fr", "voatiengviet.com",
    "reuters.com", "apnews.com", "bloomberg.com", "ft.com", "wsj.com",
    "nytimes.com", "washingtonpost.com", "theguardian.com", "economist.com",
    "cnn.com", "aljazeera.com", "dw.com", "france24.com", "euronews.com",
    "nikkei.com", "asia.nikkei.com", "scmp.com", "cnbc.com", "politico.com",
    "politico.eu", "axios.com", "npr.org", "abcnews.go.com", "cbsnews.com",
    "nbcnews.com", "foreignpolicy.com", "foreignaffairs.com", "kyivindependent.com",
    "timesofisrael.com", "straitstimes.com", "channelnewsasia.com", "japantimes.co.jp",
    "koreaherald.com", "yonhapnews.co.kr", "thediplomat.com", "lemonde.fr",
    "time.com", "newsweek.com", "usnews.com", "ukrinform.net", "tass.com",
    "globaltimes.cn", "xinhuanet.com", "news.cn",
    # Campuchia, Thái Lan, Lào, Đông Nam Á
    "rfa.org", "khmertimeskh.com", "phnompenhpost.com", "freshnewsasia.com", "freshnews.com.kh", "akp.gov.kh", "cambodianess.com", "ncct.gov.kh", "mowram.gov.kh", "nacd.gov.kh",
    "kohsantepheapdaily.com.kh", "postkhmer.com", "camboja.news", "mowa.gov.kh", "inspection.gov.kh", "mosvy.gov.kh", "mcs.gov.kh", "moi.go.th", "isoc.go.th", "bangkokpost.com", "nationthailand.com",
    "thaipbs.or.th", "thairath.co.th", "matichon.co.th", "khaosodenglish.com", "khaosod.co.th", "mfa.go.th", "nsc.go.th", "dsi.go.th", "amlo.go.th", "royalthaipolice.go.th", "oncb.go.th", "customs.go.th", "bot.or.th", "moc.go.th", "mof.go.th", "rta.mi.th", "misti.gov.kh", "mef.gov.kh", "mpwt.gov.kh", "immigration.gov.kh", "interior.gov.kh", "police.gov.kh", "ncdm.gov.kh",
    "laotiantimes.com", "kpl.gov.la", "vientianetimes.org.la", "irrawaddy.com", "inquirer.net", "rappler.com",
    "kompas.com", "thejakartapost.com", "antaranews.com", "bernama.com", "thestar.com.my", "malaymail.com",
    "cnc.com.kh", "dap-news.com", "kampucheathmey.com", "thmeythmey.com", "voakhmer.com", "cambojanews.com",
    "kiripost.com", "kiripo.st", "btv.com.kh", "tvk.gov.kh", "thehill.com", "foxnews.com", "usatoday.com", "peopledaily.com.cn", "ecns.cn", "caixin.com", "thethaiger.com", "thaienquirer.com", "thaipbsworld.com", "pattayamail.com", "voanews.com", "southeastasiaglobe.com", "vodhotnews.com", "rasmeinews.com", "cc-times.com", "jianhuadaily.com", "sabay.com.kh",
    "dailynews.co.th", "bangkokbiznews.com", "posttoday.com", "prachachat.net", "thansettakij.com",
    "tnnthailand.com", "ch3plus.com", "amarintv.com", "pptvhd36.com", "mgronline.com", "naewna.com",
    "springnews.co.th", "workpointtoday.com", "thestandard.co", "thaipost.net", "nationtv.tv", "komchadluek.net",
    "thepaper.cn", "ifeng.com", "sina.com.cn", "163.com", "sohu.com", "huanqiu.com", "chinanews.com.cn",
    "cctv.com", "guancha.cn", "zaobao.com.sg", "zaobao.com", "voachinese.com", "cna.com.tw", "udn.com",
    "ltn.com.tw", "hk01.com", "rfa.org", "cambodiadaily.com", "aseanbriefing.com",
    # Trung, Nhật, Hàn, Nga, châu Âu
    "people.cn", "chinadaily.com.cn", "cgtn.com", "nhk.or.jp", "asahi.com", "mainichi.jp", "yomiuri.co.jp",
    "kyodonews.net", "yna.co.kr", "chosun.com", "joongang.co.kr", "hani.co.kr", "ria.ru", "rbc.ru", "kommersant.ru",
    "interfax.ru", "lefigaro.fr", "liberation.fr", "spiegel.de", "faz.net", "elpais.com", "bbc.com",
]



# =====================================================================================
# GÓI BÁO THEO NGÔN NGỮ – bật trong ⚙️ Cài đặt → 🗣 Ngôn ngữ báo.
# Chỉ cần ghi TRANG CHỦ: bot tự dò RSS; báo không có RSS thì bot theo dõi trang chủ và
# báo bài mới xuất hiện (tôn trọng robots.txt). Muốn thêm báo: thêm 1 dòng {"name", "url"}.
# =====================================================================================
LANG_SOURCES = {
    "km": [  # 🇰🇭 Báo tiếng Khmer
        {"name": "Fresh News", "url": "https://www.freshnewsasia.com/"},
        {"name": "AKP (Thông tấn xã Campuchia)", "url": "https://akp.gov.kh/kh"},
        {"name": "DAP News", "url": "https://www.dap-news.com/"},
        {"name": "Kampuchea Thmey", "url": "https://www.kampucheathmey.com/"},
        {"name": "Thmey Thmey", "url": "https://thmeythmey.com/"},
        {"name": "Post Khmer", "url": "https://www.postkhmer.com/"},
        {"name": "CNC News", "url": "https://www.cnc.com.kh/"},
    ],
    "zh": [  # 🇨🇳 Báo tiếng Trung (gồm báo Hoa ngữ ở Campuchia)
        {"name": "柬中时报 Cambodia China Times", "url": "https://www.cc-times.com/"},
        {"name": "柬华日报 Jianhua Daily", "url": "https://jianhuadaily.com/"},
        {"name": "新华网 Xinhua", "url": "https://www.news.cn/"},
        {"name": "联合早报 Zaobao", "url": "https://www.zaobao.com.sg/"},
        {"name": "人民网 People's Daily", "url": "https://world.people.com.cn/"},
    ],
    "th": [  # 🇹🇭 Báo tiếng Thái
        {"name": "Thai Rath", "url": "https://www.thairath.co.th/"},
        {"name": "Matichon", "url": "https://www.matichon.co.th/"},
        {"name": "Thai PBS", "url": "https://www.thaipbs.or.th/news"},
        {"name": "Khaosod", "url": "https://www.khaosod.co.th/"},
        {"name": "Manager Online (MGR)", "url": "https://mgronline.com/"},
        {"name": "Naewna", "url": "https://www.naewna.com/"},
        {"name": "Krungthep Turakij", "url": "https://www.bangkokbiznews.com/sitemap/latest"},
        {"name": "The Standard", "url": "https://thestandard.co/"},
        {"name": "Bangkok Post", "url": "https://www.bangkokpost.com/"},
        {"name": "The Nation", "url": "https://www.nationthailand.com/"},
    ],
    "lo": [  # 🇱🇦 Báo tiếng Lào
        {"name": "KPL (Thông tấn xã Lào)", "url": "https://kpl.gov.la/"},
        {"name": "Pasaxon", "url": "https://www.pasaxon.org.la/"},
    ],
}


# =====================================================================================
# CAMPUCHIA – THỨ TỰ ƯU TIÊN NGUỒN
#   Tầng 1 🏛  Trang CHÍNH THỨC của cơ quan nhà nước (bài đăng = thông cáo chính thức)
#   Tầng 2 📰  Báo chính thống lớn (Fresh News, AKP…)
#   Tầng 3     Các nguồn khác
# =====================================================================================
OFFICIAL_SITES = [   # tầng 1 – bot tự dò RSS, không có thì theo dõi trang chủ
    {"name": "Văn phòng Chính phủ – Press OCM", "url": "https://pressocm.gov.kh/"},
    {"name": "Bộ Ngoại giao & Hợp tác quốc tế (MFAIC)", "url": "https://www.mfaic.gov.kh/"},
    {"name": "Bộ Quốc phòng", "url": "https://www.mod.gov.kh/"},
    {"name": "Bộ Kinh tế & Tài chính (MEF)", "url": "https://mef.gov.kh/"},
    {"name": "Ngân hàng Quốc gia (NBC)", "url": "https://www.nbc.gov.kh/"},
    {"name": "Tổng cục Hải quan (GDCE)", "url": "https://www.customs.gov.kh/"},
    {"name": "Bộ Nội vụ", "url": "https://www.interior.gov.kh/en"},
    {"name": "Bộ Thông tin", "url": "https://www.information.gov.kh/"},
    {"name": "Bộ Thông tin – cổng thông tin hiện hành", "url": "https://info.gov.kh/"},
    {"name": "Bộ Thương mại", "url": "https://www.moc.gov.kh/"},
    {"name": "Hội đồng Phát triển Campuchia (CDC)", "url": "https://www.cdc.gov.kh/", "no_rss_redirect": True},
    # 09/12/2026: trang chủ CDC chỉ liệt kê 3 bài chọn lọc và có lúc đọc 0 bài ("0 bài trên trang chủ"), nên bản tin
    # đầu tư tháng 11 (đăng 09/12, chỉ ảnh + tiêu đề Khmer) không vào bot. Trang danh sách /recent-news/ liệt kê đủ bài
    # mới; robots.txt CDC chỉ chặn /wp-admin/. Giữ trang chủ làm đường thứ hai.
    {"name": "Hội đồng Phát triển Campuchia (CDC) – tin mới", "url": "https://cdc.gov.kh/recent-news/", "no_rss_redirect": True},
    {"name": "Quốc hội Campuchia", "url": "https://en.nac.org.kh/"},
    {"name": "ODC – tổng hợp thông cáo các bộ (thay cho MEF bị chặn)", "url": "https://opendevelopmentcambodia.net/en/public_announcement_source/government"},
    # 12/12/2026: endpoint rss.xml trả 0 bài trên runner; theo dõi trang chủ và danh mục Business News của AKP.
    {"name": "AKP – Thông tấn xã Campuchia", "url": "https://akp.gov.kh/"},
    {"name": "Truyền hình quốc gia TVK", "url": "https://www.tvk.gov.kh/"},
    {"name": "Tổng cục Xuất nhập cảnh", "url": "https://immigration.gov.kh/"},
    {"name": "Tổng cục Thuế Campuchia (GDT)", "url": "https://www.tax.gov.kh/"},
    {"name": "Ủy ban Bầu cử Quốc gia (NEC)", "url": "https://www.nec.gov.kh/"},
    {"name": "Bộ Công chính", "url": "https://www.mpwt.gov.kh/"},
    {"name": "Bộ Nông nghiệp", "url": "https://www.maff.gov.kh/"},
    {"name": "Bộ Lao động", "url": "https://www.mlvt.gov.kh/"},
    {"name": "Bộ Ngoại giao Thái Lan", "url": "https://www.mfa.go.th/en/page/news"},
    # 31/12/2026: /en/page/news chỉ là trang chỉ mục không có ngày bài; chuyên mục /press-release có đủ thông cáo mới.
    {"name": "Bộ Ngoại giao Thái Lan – thông cáo báo chí", "url": "https://www.mfa.go.th/en/content-category/press-release", "no_rss_redirect": True},

    {"name": "Ngân hàng Trung ương Thái Lan (BOT)", "url": "https://www.bot.or.th/"},
    # 31/12/2026: trang HTML tin tức của BOT dựng bằng React/AEM; dùng API JSON AEM công khai (year=0, robots.txt cho phép).
    {"name": "Ngân hàng Trung ương Thái Lan (API EN)", "url": "https://www.bot.or.th/content/bot/en/news-and-media/news/jcr:content/root/container/newslisting_copy.newsListingResults.10.p0.descending.0.sk0.true.json", "no_rss_redirect": True},
    {"name": "Ngân hàng Trung ương Thái Lan (API TH)", "url": "https://www.bot.or.th/content/bot/th/news-and-media/news/jcr:content/root/container/newslisting.newsListingResults.10.p0.descending.0.sk0.true.json", "no_rss_redirect": True},
    # Danh mục tin tiếng Thái (kiểm tra robots + parser 16/12/2026). Trang /en/ cũ quảng cáo RSS Joomla rỗng.
    {"name": "Văn phòng Chống rửa tiền Thái Lan (AMLO)", "url": "https://www.amlo.go.th/index.php/th/news", "no_rss_redirect": True},
    {"name": "Cảnh sát Hoàng gia Thái Lan", "url": "https://royalthaipolice.go.th/th/main"},
    {"name": "Ủy ban Kiểm soát Ma túy Thái Lan (ONCB)", "url": "https://www.oncb.go.th/information-news"},
    {"name": "Cơ quan Chống tham nhũng (ACU)", "url": "https://acu.gov.kh/"},

    {"name": "Bộ Mỏ & Năng lượng", "url": "https://mme.gov.kh/"},
    {"name": "Bộ Bưu chính & Viễn thông", "url": "https://mptc.gov.kh/"},


    {"name": "Bộ Môi trường", "url": "https://moe.gov.kh/"},
    # 22/12/2026: đã dò bằng bộ đọc của bot trên runner (robots cho phép, lấy được bài thật).
    {"name": "Bộ Văn hóa & Mỹ thuật (MCFA)", "url": "https://mcfa.gov.kh/"},
    {"name": "Cơ quan Quản lý Viễn thông (TRC) – thông cáo", "url": "https://www.trc.gov.kh/en/media/news-releases", "no_rss_redirect": True},
    {"name": "Bộ Phát triển nông thôn", "url": "https://www.mrd.gov.kh/"},
    {"name": "Bộ Tư pháp – Thư viện pháp luật số", "url": "https://digitallibrary.moj.gov.kh/"},
    {"name": "Tổng cục Ngân khố Quốc gia", "url": "https://www.treasury.gov.kh/"},
    {"name": "Viện Thống kê Quốc gia (NIS)", "url": "https://nis.gov.kh/"},
    {"name": "Ban Thư ký Nhà nước về Hàng không Dân dụng (SSCA)", "url": "https://civilaviation.gov.kh/"},
    {"name": "Ủy ban Quốc gia phòng, chống mua bán người (NCCT)", "url": "https://www.ncct.gov.kh/"},
    {"name": "Bộ Các vấn đề Phụ nữ (MOWA)", "url": "https://mowa.gov.kh/en/"},
    {"name": "Bộ Thanh tra Campuchia", "url": "https://inspection.gov.kh/"},
    {"name": "Ủy ban Quốc gia Quản lý Thiên tai (NCDM)", "url": "https://ncdm.gov.kh/public/news"},
    {"name": "Chính phủ Thái Lan (thailand.go.th)", "url": "https://www.thailand.go.th/"},
    {"name": "Cục Quan hệ công chúng Thái Lan (PRD)", "url": "https://thailand.prd.go.th/en"},
    # RSS riêng của phía Thái (24/11): trang chủ không khai báo RSS nên bot không tự dò được.
    # (31/12/2026: gỡ useful-rss vì đã ngừng đăng từ 08/09/2026; giữ issue-rss vẫn cập nhật đều.)
    {"name": "Chính phủ Thái Lan – vấn đề nổi bật (RSS)", "url": "https://thailand.go.th/issue-rss"},
    {"name": "PRD Thái Lan – Thái Lan–Campuchia/UNCLOS (RSS)", "url": "https://thailand.prd.go.th/en/content/category/xml/id/3243"},
    # The Nation Thailand: trang danh mục News có 15+ liên kết bài, robots.txt cho phép /category/news.
    {"name": "The Nation Thailand – News", "url": "https://www.nationthailand.com/category/news"},
    {"name": "Đại sứ quán Mỹ tại Campuchia", "url": "https://kh.usembassy.gov/"},
    {"name": "Đại sứ quán Mỹ tại Campuchia (RSS)", "url": "https://kh.usembassy.gov/feed/"},
    # RSS tin chính thức; trang chủ không qua được bộ phân tích, còn feed được robots cho phép.
    {"name": "ASEAN – News (RSS)", "url": "https://asean.org/category/news/feed/"},
    # ADB Cambodia page trả HTTP 403 trên runner; dùng RSS chính thức của ADB (tin tức + ấn phẩm).
    {"name": "ADB – thông cáo và tin tức (RSS)", "url": "https://feeds.feedburner.com/adb_news"},
    {"name": "ADB – báo cáo và ấn phẩm (RSS)", "url": "https://feeds.feedburner.com/adb_publications"},
    {"name": "Ngân hàng Thế giới – Campuchia", "url": "https://www.worldbank.org/en/country/cambodia"},
    {"name": "Ngân hàng Thế giới – Campuchia (API tin tức)", "url": "https://webapi.worldbank.org/aemsite/everything/search", "no_rss_redirect": True},
    {"name": "Ngân hàng Thế giới – Campuchia (Báo cáo WDS)", "url": "https://search.worldbank.org/api/v3/wds?format=json&count_exact=Cambodia&majdocty=Publications+%26+Research&rows=10&srt=docdt&order=desc", "no_rss_redirect": True},
    # Các đầu mối quốc tế có giá trị đã xuất hiện trong bộ sự kiện đối chứng; fetcher vẫn phải tự kiểm tra robots.
    {"name": "GDCE – Cổng thống kê thương mại quốc tế", "url": "https://stats.customs.gov.kh/en"},
    {"name": "UN Comtrade – Thống kê thương mại Campuchia", "url": "https://comtradeapi.un.org/public/v1/preview/C/A/HS?reporterCode=116&partnerCode=0&cmdCode=TOTAL&partner2Code=0&motCode=0&customsCode=C00&maxRecords=10", "no_rss_redirect": True},
    {"name": "IMF – Campuchia", "url": "https://www.imf.org/en/Countries/KHM", "no_rss_redirect": True},
    {"name": "Phủ Tổng thống Pháp – Élysée", "url": "https://www.elysee.fr/en"},
    {"name": "Tổ chức Quốc tế Pháp ngữ (OIF)", "url": "https://www.francophonie.org/"},
]
OFFICIAL_DOMAINS = ["gov.kh", "usembassy.gov", "state.gov", "treasury.gov", "justice.gov", "un.org", "ohchr.org", "unodc.org", "icj-cij.org", "adb.org", "imf.org", "aiib.org", "ifad.org", "data.mef.gov.kh", "stats.customs.gov.kh", "comtradeapi.un.org", "eeas.europa.eu", "fmprc.gov.cn", "mofa.go.jp", "dfat.gov.au", "kln.gov.my", "mea.gov.in", "kh.usembassy.gov", "thailand.go.th", "prd.go.th", "national-assembly.org.kh", "nac.org.kh", "senate.gov.kh", "mfa.go.th", "mod.go.th", "thaigov.go.th", "moi.go.th", "isoc.go.th", "rta.mi.th", "nsc.go.th", "dsi.go.th", "amlo.go.th", "customs.go.th", "bot.or.th", "moc.go.th", "mof.go.th", "royalthaipolice.go.th", "oncb.go.th", "asean.org", "adb.org", "worldbank.org", "search.worldbank.org", "webapi.worldbank.org", "documents.worldbank.org", "elysee.fr", "francophonie.org", "pm.gc.ca"]   # domain đã xác minh là cơ quan/chính phủ chính thức; mọi trang .gov.kh đều được coi là chính thức
MAINSTREAM_KH = ["freshnewsasia.com", "freshnews.com.kh", "dap-news.com", "kampucheathmey.com", "thmeythmey.com",
                 "kohsantepheapdaily.com.kh", "postkhmer.com", "cnc.com.kh", "khmertimeskh.com",
                 "phnompenhpost.com", "cambodianess.com", "cambojanews.com", "kiripost.com", "tvk.gov.kh",
                 "cc-times.com", "jianhuadaily.com", "sabay.com.kh", "vodhotnews.com", "voakhmer.com", "rasmeinews.com"]

# Báo / kênh Telegram TIẾNG ANH chuyên về Campuchia. Cổng từ khóa của collect_keyword đòi tiêu đề có chữ
# "Cambodia/Khmer/Phnom Penh/Hun…" nên tin đúng chủ đề mà tiêu đề không có chữ đó (Funan Techo, biên giới,
# "20,000 yet to return home"…) bị loại trước AI (SỔ LỖI #27). Với các nguồn này cổng chữ bị bỏ qua, AI ai_relevant quyết định.
CAMBODIA_EN_OUTLETS = ["cambodianess.com", "khmertimeskh.com", "phnompenhpost.com", "kiripost.com", "kiripo.st", "cambojanews.com", "en.kampucheathmey.com"]
CAMBODIA_EN_CHANNELS = ["khmertimesbreakingnews", "freshnewsinternational", "thephnompenhpost", "kiripostmedia"]
CAMBODIA_KH_OUTLETS = ["freshnewsasia.com", "freshnews.com.kh", "dap-news.com", "kampucheathmey.com", "thmeythmey.com",
                       "kohsantepheapdaily.com.kh", "postkhmer.com", "cnc.com.kh", "rasmeinews.com", "vodhotnews.com",
                       "voakhmer.com", "sabay.com.kh"]
CAMBODIA_KH_CHANNELS = ["kiripostkhmer", "freshnewsasia"]

# Dấu hiệu THÔNG CÁO CHÍNH THỨC trong tiêu đề / nội dung
STATEMENT_WORDS = ["សេចក្តីថ្លែងការណ៍", "សេចក្ដីថ្លែងការណ៍", "សេចក្តីប្រកាសព័ត៌មាន", "សេចក្ដីប្រកាសព័ត៌មាន",
                   "សេចក្តីជូនដំណឹង", "សេចក្ដីជូនដំណឹង", "ព្រឹត្តិបត្រព័ត៌មាន", "សេចក្តីប្រកាស", "សារលិខិត",
                   "ថ្លែងការណ៍រួម", "press release", "statement", "joint statement", "communiqué", "announcement",
                   "thông cáo", "tuyên bố chung", "แถลงการณ์", "ประกาศ", "声明", "公告", "新闻公报"]

# Kênh Telegram: bot gợi ý tìm theo các tên này (chỉ nên thêm kênh có dấu ✔️ chính thức / đúng tên cơ quan)
TG_PRESET_SEARCHES = ["Hun Manet", "Hun Sen", "Fresh News", "MFAIC", "Ministry of Foreign Affairs Cambodia",
                      "Ministry of National Defence Cambodia", "Press OCM", "AKP Cambodia",
                      "ហ៊ុន ម៉ាណែត", "ក្រសួងការបរទេស", "ក្រសួងការពារជាតិ"]

# BẢNG THUẬT NGỮ / TIẾNG LÓNG cho AI khi tóm tắt & dịch (thêm trong Telegram bằng /thuatngu từ = nghĩa)
GLOSSARY = {
    "ปุ๋ย": "tân binh / lính mới (tiếng lóng quân đội Thái) – KHÔNG phải phân bón",
    "សម្តេចមហាបវរធិបតី": "Samdech Moha Borvor Thipadei – tước hiệu của Thủ tướng Hun Manet",
    "សម្តេចធិបតី": "Samdech Thipadei – Thủ tướng Hun Manet",
    "សម្តេចអគ្គមហាសេនាបតីតេជោ": "Samdech Techo – Hun Sen (Chủ tịch Thượng viện)",
    "សម្តេចតេជោ": "Samdech Techo – Hun Sen",
    "ទ.ព.ខ": "Quân đội Hoàng gia Campuchia (RCAF)",
    "កងទ័ពជើងគោក": "Lục quân",
    "កងទ័ពជើងទឹក": "Hải quân",
    "កងទ័ពអាកាស": "Không quân",
    "ព្រែកជីកហ្វូណនតេជោ": "kênh đào Funan Techo",
    "ทบ.": "Lục quân Thái Lan (RTA)",
    "กองทัพภาคที่ 2": "Quân khu 2 của Thái (phụ trách biên giới Campuchia)",
    "ฉก.": "lực lượng đặc nhiệm",
    # 24/12: cấp bậc quân đội/công an và chức danh cảnh sát (bot từng dịch ឧត្តមសេនីយ៍ឯក thành 'Thiếu úy Đặc biệt').
    "នាយឧត្តមសេនីយ៍": "Đại tướng 5 sao",
    "ឧត្តមសេនីយ៍ឯក": "Đại tướng",
    "ឧត្តមសេនីយ៍ទោ": "Trung tướng",
    "ឧត្តមសេនីយ៍ត្រី": "Thiếu tướng",
    "វរសេនីយ៍ឯក": "Đại tá",
    "វរសេនីយ៍ទោ": "Trung tá",
    "វរសេនីយ៍ត្រី": "Thiếu tá",
    "អនុសេនីយ៍ឯក": "Đại úy",
    "អនុសេនីយ៍ទោ": "Trung úy",
    "អនុសេនីយ៍ត្រី": "Thiếu úy",
    "អគ្គស្នងការនគរបាលជាតិ": "Tổng cục trưởng Cảnh sát Quốc gia",
    "អគ្គស្នងការរងនគរបាលជាតិ": "Phó Tổng cục trưởng Cảnh sát Quốc gia",
    "ស្នងការនគរបាលខេត្ត": "Giám đốc Công an tỉnh",
    "ស្នងការរងនគរបាលខេត្ត": "Phó Giám đốc Công an tỉnh",
    # 24/12: tránh dịch sai Chủ tịch Quốc hội thành Thủ tướng (W67) và giữ tên tiếng Anh gây trượt so trùng (W19).
    "សម្តេចប្រធានរដ្ឋសភា": "Chủ tịch Quốc hội Campuchia (Samdech Chủ tịch Quốc hội – KHÔNG phải Thủ tướng)",
    "ប្រធានរដ្ឋសភា": "Chủ tịch Quốc hội",
    "National Bank of Cambodia": "Ngân hàng Quốc gia Campuchia (NBC)",
    # 30/12: tránh dịch nhầm Bộ Nội vụ (ក្រសួងមហាផ្ទៃ) thành Bộ Quốc phòng khi chạy mô hình dự phòng.
    "ក្រសួងមហាផ្ទៃ": "Bộ Nội vụ Campuchia (KHÔNG phải Bộ Quốc phòng)",
    "ក្រសួងការពារជាតិ": "Bộ Quốc phòng Campuchia",
    # 31/12: tránh dịch ảo giác tên bộ trưởng/hội nghị Pháp ngữ, chức danh Quốc vụ khanh và người phát ngôn.
    "ហ្សង់ ហ្វ្រង់ស័រតាន់": "Jean-François Tan (Bộ trưởng phụ trách Văn phòng Thủ tướng Campuchia – KHÔNG phải Heng Samrin)",
    "តាន់ ហ្សង់ហ្វ្រង់ស័រ": "Jean-François Tan (Bộ trưởng phụ trách Văn phòng Thủ tướng Campuchia – KHÔNG phải Heng Samrin)",
    "ហ្វ្រង់កូហ្វូនី": "Pháp ngữ (Francophonie)",
    "រដ្ឋលេខាធិការ": "Quốc vụ khanh (KHÔNG phải Quốc khánh)",
    "អនុរដ្ឋលេខាធិការ": "Phó Quốc vụ khanh",
    "ប៉ែន បូណា": "Pen Bona (người phát ngôn Chính phủ Campuchia)",
    # 01/01: tránh dịch nhầm tên tiếng Trung Phó Thủ tướng kiêm Bộ trưởng Nội vụ Sar Sokha thành Sar Kheng.
    "苏速卡": "Sar Sokha (Phó Thủ tướng kiêm Bộ trưởng Bộ Nội vụ Campuchia – KHÔNG phải Sar Kheng)",
}


# Nguồn mới thêm 19/11/2026: chưa báo "nguồn lỗi" trước thời điểm này (cho bot tự thử rồi mới lọc bỏ trang hỏng)
PROBATION_UNTIL = 1795280400
PROBATION_URLS = ['https://freshnews.com.kh/', 'https://kh.usembassy.gov/', 'https://acu.gov.kh/', 'https://mme.gov.kh/', 'https://mptc.gov.kh/', 'https://www.thailand.go.th/', 'https://thailand.prd.go.th/en']


# Cơ quan / tổ chức NƯỚC NGOÀI: nguồn được tin cậy về xuất xứ; nội dung vẫn phải qua bộ lọc liên quan để loại tin nội địa không thuộc phạm vi.
FOREIGN_OFFICIAL_DOMAINS = ['state.gov', 'treasury.gov', 'justice.gov', 'fincen.gov', 'usembassy.gov', 'whitehouse.gov', 'congress.gov', 'un.org', 'ohchr.org', 'unodc.org', 'icj-cij.org', 'interpol.int', 'fatf-gafi.org', 'adb.org', 'imf.org', 'worldbank.org', 'aiib.org', 'ifad.org', 'eeas.europa.eu', 'europa.eu', 'europarl.europa.eu', 'gov.uk', 'diplomatie.gouv.fr', 'auswaertiges-amt.de', 'fmprc.gov.cn', 'gov.cn', 'mofa.go.jp', 'go.jp', 'mofa.go.kr', 'dfat.gov.au', 'mea.gov.in', 'kln.gov.my', 'mfa.gov.sg', 'mfa.go.th', 'thaigov.go.th', 'moi.go.th', 'isoc.go.th', 'nsc.go.th', 'dsi.go.th', 'amlo.go.th', 'royalthaipolice.go.th', 'oncb.go.th', 'customs.go.th', 'bot.or.th', 'moc.go.th', 'mof.go.th', 'rta.mi.th', 'elysee.fr', 'francophonie.org', 'pm.gc.ca']


# Kênh Telegram CÔNG KHAI đọc qua t.me/s/<tên> (web_reader.py) – đã kiểm chứng 21/11/2026, không cần tài khoản phụ.
# official=True: nguồn chính thức; False: báo chí. Chỉ nạp 1 lần vào state["channels"] khi bot chưa có kênh nào.
DEFAULT_CHANNELS = [
    # AKP News – kênh công khai đã xác minh liên kết ngược về akp.gov.kh.
    {"u": "TheAKP", "title": "AKP News – Thông tấn xã Campuchia", "official": True},
    {"u": "modgovkhm", "title": "Bộ Quốc phòng Campuchia", "official": True},
    {"u": "moi_news", "title": "Bộ Nội vụ Campuchia", "official": True},
    {"u": "MFAICNEWS", "title": "Bộ Ngoại giao Campuchia (MFAIC)", "official": True},
    {"u": "ministryofinformation", "title": "Bộ Thông tin Campuchia", "official": True},
    {"u": "mefcambodia", "title": "Bộ Kinh tế và Tài chính Campuchia", "official": True},
    {"u": "royalcambodianarmy", "title": "Lục quân Hoàng gia Campuchia", "official": True},
    {"u": "Dr_Hunmanetofcambodia", "title": "Thủ tướng Hun Manet", "official": True},
    {"u": "SarSokha_Speech", "title": "Phó Thủ tướng Sar Sokha", "official": True},
    # (31/12/2026: gỡ @PressOCMOfficial vì kênh bỏ hoang từ 31/05/2026; web https://pressocm.gov.kh/ vẫn hoạt động tốt.)

    # Kênh cơ quan chính thức đã đối chiếu danh tính/nguồn liên kết; kiểm tra t.me/s ngày 01/12/2026.
    {"u": "mcsgovkh", "title": "Bộ Công vụ Campuchia", "official": True},
    {"u": "mptcgovkh", "title": "Bộ Bưu chính & Viễn thông Campuchia", "official": True},
    {"u": "mmecambodiaofficial", "title": "Bộ Mỏ & Năng lượng Campuchia", "official": True},
    {"u": "GDIOfficial", "title": "Tổng cục Xuất nhập cảnh Campuchia (GDI)", "official": True},
    {"u": "mpwtnews", "title": "MPWT News – bản tin tổng hợp ngành giao thông", "official": False},
    {"u": "ncctcambodia", "title": "Ủy ban Quốc gia phòng, chống mua bán người (NCCT)", "official": True},
    {"u": "gcnp_news", "title": "Tổng cục Cảnh sát Quốc gia Campuchia (GCNP)", "official": True},
    {"u": "ncdmcambodia", "title": "Ủy ban Quốc gia Quản lý Thiên tai (NCDM)", "official": True},
    # Phnom Penh Post: website HTTP 403; dùng Telegram đã xác minh và tìm kiếm theo domain.
    {"u": "thephnompenhpost", "title": "The Phnom Penh Post", "official": False},
    {"u": "kiripostmedia", "title": "Kiripost", "official": False},
    {"u": "kiripostkhmer", "title": "Kiripost Khmer", "official": False},
    {"u": "freshnewsasia", "title": "Fresh News (Khmer)", "official": False},
    {"u": "freshnewsinternational", "title": "Fresh News English", "official": False},
    {"u": "khmertimesbreakingnews", "title": "Khmer Times Breaking News", "official": False},
    # RFI Khmer: kênh công khai có dấu xác minh, nguồn báo chí quốc tế độc lập.
    {"u": "RFI_Km", "title": "RFI Khmer", "official": False},
    {"u": "kohsantepheapdaily", "title": "Koh Santepheap Daily", "official": False},
    # 20/12/2026: thay website lỗi bằng kênh Telegram được chính website của họ dẫn tới.
    {"u": "sabaydigital", "title": "Sabay News", "official": False},
    {"u": "cmaa_cambodia", "title": "Cơ quan Hành động bom mìn Campuchia (CMAA)", "official": True},
    {"u": "MLMUPCofCambodia", "title": "Bộ Quản lý đất đai (MLMUPC)", "official": True},
    # 28/12/2026: đường đọc hộ qua r.jina.ai trả 401 từ 25/12 nên mất MISTI và Thượng viện. infomisti được chính trang misti.gov.kh
    # dẫn tới; spmhunsen (có dấu xác minh) là kênh của Chủ tịch Thượng viện, Chủ tịch CPP. senateCambodia chỉ đăng link nội bộ hỏng.
    {"u": "infomisti", "title": "Bộ Công nghiệp, KH, CN và Đổi mới (MISTI)", "official": True},
    {"u": "spmhunsen", "title": "Chủ tịch Thượng viện Hun Sen", "official": True},
    # 31/12/2026: kiểm toán nguồn — bổ sung 3 kênh Telegram chính thức đã đối chiếu từ website .gov.kh và kiểm sống t.me/s:
    # @mocnewsfeed (tích xanh, liên kết từ moc.gov.kh), @cdc_cambodia (tích xanh, liên kết từ cdc.gov.kh),
    # @gdcecambodia (liên kết từ customs.gov.kh). NBC xác nhận không có kênh Telegram chính thức.
    {"u": "mocnewsfeed", "title": "Bộ Thương mại Campuchia (MOC)", "official": True},
    {"u": "cdc_cambodia", "title": "Hội đồng Phát triển Campuchia (CDC)", "official": True},
    {"u": "gdcecambodia", "title": "Tổng cục Hải quan và Thuế TTĐB Campuchia (GDCE)", "official": True},
]
