"""Hồi quy chặn xác định 3 mẫu rác tiếng Khmer rõ ràng (gk18, gk20, gk21) trong pre_decide."""
import bot
import filter_rules


def _item(iid, title, domain="freshnews.com.kh"):
    return {
        "id": iid,
        "title": title,
        "desc": "",
        "domain": domain,
        "source": "Fresh News",
        "link": f"https://{domain}/news/{iid}",
        "official": False,
    }


def test_drops_military_base_wedding_ban_gk18():
    it = _item(
        "gk18",
        "ហាមយកមូលដ្ឋានកងទ័ព រៀបចំពិធីអាពាហ៍ពិពាហ៍ និងកម្មវិធីផ្សេងៗជាលក្ខណៈឯកជន ឬសកម្មភាពប៉ះពាល់ដល់សន្តិសុខ",
    )
    assert filter_rules.is_clear_non_news_noise(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False


def test_drops_holiday_congratulatory_message_gk20():
    it = _item(
        "gk20",
        "សម្តេចមហាបវរធិបតី ហ៊ុន ម៉ាណែត ចេញសារលិខិតក្នុងឱកាសអបអរសាទរទិវាជាតិ-អន្តរជាតិ ប្រយុទ្ធប្រឆាំងអំពើពុករលួយ ៩ធ្នូ",
    )
    assert filter_rules.is_clear_non_news_noise(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False


def test_drops_domestic_forestry_directive_gk21():
    it = _item(
        "gk21",
        "ក្រសួងបរិស្ថាន ចេញសេចក្តីណែនាំបន្ទាន់ដើម្បីទប់ស្កាត់ការបំផ្លាញដើមឈើក្នុងតំបន់ការពារធម្មជាតិ និងព្រមានចាត់វិធានការច្បាប់យ៉ាងតឹងរ៉ឹង",
    )
    assert filter_rules.is_clear_non_news_noise(it) is True
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False


def test_preserves_substantive_military_and_border_khmer_news():
    border_it = _item(
        "keep-border",
        "កងទ័ពកម្ពុជា-ថៃ ជួបពិភាក្សាអំពីសន្តិសុខព្រំដែន និងបទឈប់បាញ់",
    )
    msg_with_policy = _item(
        "keep-msg",
        "សារលិខិតអបអរសាទរ និងកិច្ចព្រមព្រៀងពន្ធគយថ្មីនៅព្រំដែន",
    )
    assert filter_rules.is_clear_non_news_noise(border_it) is False
    assert filter_rules.is_clear_non_news_noise(msg_with_policy) is False
