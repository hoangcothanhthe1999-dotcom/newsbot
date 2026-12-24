"""Regression tests for missing Khmer/English leadership and central bank titles in GLOSSARY (W67, W19, 24/12)."""
from sources import GLOSSARY


def test_glossary_maps_national_assembly_president_not_pm():
    assert "Chủ tịch Quốc hội" in GLOSSARY["សម្តេចប្រធានរដ្ឋសភា"]
    assert "Chủ tịch Quốc hội" in GLOSSARY["ប្រធានរដ្ឋសភា"]


def test_glossary_maps_national_bank_of_cambodia_to_vietnamese():
    assert "Ngân hàng Quốc gia Campuchia" in GLOSSARY["National Bank of Cambodia"]
