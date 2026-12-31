"""Kiểm thử 31/12-3: từ khóa Khmer 'ភៀសសឹក' (người tản cư / di tản) phải qua cổng ưu tiên từ khóa
để không bỏ sót các bản tin sớm như kohsantepheapdaily/65254 (sớm 18h17p hơn W17).
"""

import filter_rules as fr


def test_khmer_displaced_citizens_passes_keyword_gate_priority():
    it = {
        "title": "ពលរដ្ឋភៀសសឹកនៅខេត្តព្រះវិហារ ទទួលបានជំនាញកសិកម្ម ដើម្បីបង្កើតមុខរបរ",
        "desc": "December 30, 2026 Koh Santepheap",
        "source": "Koh Santepheap",
    }
    assert fr.is_keyword_gate_priority(it) is True


def test_khmer_displaced_with_zwsp_passes_keyword_gate_priority():
    it = {
        "title": "ការជួយដល់ពលរដ្ឋភៀស\u200bសឹកនៅតាមតំបន់ព្រំដែន",
        "desc": "",
        "source": "Fresh News",
    }
    assert fr.is_keyword_gate_priority(it) is True


def test_unrelated_khmer_item_still_not_priority():
    it = {
        "title": "ពិធីសម្ពោធព្រះវិហារវត្តថ្មី",
        "desc": "",
        "source": "Fresh News",
    }
    assert fr.is_keyword_gate_priority(it) is False
