"""Regression tests for HTML charset decoding to prevent ISO-8859-1 mojibake (FAIL -> FIX -> PASS)."""

import requests

import bot


def _make_response(content: bytes, content_type: str = "text/html", url: str = "https://world.people.com.cn/"):
    r = requests.Response()
    r.status_code = 200
    r.url = url
    r._content = content
    r.headers["Content-Type"] = content_type
    # Simulate requests' RFC 2616 fallback when Content-Type omits charset.
    if "charset=" not in content_type.lower():
        r.encoding = "ISO-8859-1"
    else:
        r.encoding = content_type.split("charset=", 1)[1].split(";", 1)[0].strip()
    return r


def test_fetch_source_decodes_utf8_html_without_header_charset(monkeypatch):
    title = "新华社仰光12月21日电 缅甸2026年农业项目启动"
    html = (
        f'<html><head><meta charset="utf-8"></head><body>'
        f'<a href="/n1/2026/1222/c1002-1.html">{title}</a>'
        f'<a href="/n1/2026/1222/c1002-2.html">国际新闻第二条测试标题长一点</a>'
        f'<a href="/n1/2026/1222/c1002-3.html">国际新闻第三条测试标题长一点</a>'
        f"</body></html>"
    ).encode()
    resp = _make_response(html, content_type="text/html", url="https://world.people.com.cn/utf8/")

    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)
    monkeypatch.setattr(bot, "robots_get", lambda _url, **_kw: resp)
    monkeypatch.setitem(bot.STATE, "pg", {})
    monkeypatch.setitem(bot.STATE, "pg_last", {})
    monkeypatch.setitem(bot.STATE, "pg_sig", {})

    items = bot.fetch_source("https://world.people.com.cn/utf8/", "People's Daily")
    titles = [it["title"] for it in items]
    assert any(title in t for t in titles), f"Expected UTF-8 title, got mojibake: {titles}"
    assert all("æ–°" not in t for t in titles)


def test_fetch_source_decodes_gb18030_html_from_meta_charset(monkeypatch):
    title = "澜湄合作专项基金支持缅甸农业项目启动"
    html = (
        f'<html><head><meta http-equiv="Content-Type" content="text/html; charset=gb2312"></head><body>'
        f'<a href="/n1/2026/1222/c1002-1.html">{title}</a>'
        f'<a href="/n1/2026/1222/c1002-2.html">国际新闻第二条测试标题足够长</a>'
        f'<a href="/n1/2026/1222/c1002-3.html">国际新闻第三条测试标题足够长</a>'
        f"</body></html>"
    ).encode("gb18030")
    resp = _make_response(html, content_type="text/html", url="https://world.people.com.cn/gb18030/")

    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)
    monkeypatch.setattr(bot, "robots_get", lambda _url, **_kw: resp)
    monkeypatch.setitem(bot.STATE, "pg", {})
    monkeypatch.setitem(bot.STATE, "pg_last", {})
    monkeypatch.setitem(bot.STATE, "pg_sig", {})

    items = bot.fetch_source("https://world.people.com.cn/gb18030/", "People's Daily")
    titles = [it["title"] for it in items]
    assert any(title in t for t in titles), f"Expected GB18030 title, got: {titles}"


def test_fetch_article_text_decodes_utf8_without_header_charset(monkeypatch):
    summary = "新华社仰光12月21日电：澜湄合作专项基金支持的缅甸2026年农业项目启动仪式21日在缅甸首都内比都举行，当地农业部门官员出席活动并介绍了下一阶段的合作计划与技术培训安排。"
    html = (
        f'<html><head><meta name="description" content="{summary}"></head>'
        f"<body><article><p>{summary}</p></article></body></html>"
    ).encode()
    resp = _make_response(html, content_type="text/html", url="https://world.people.com.cn/n1/2026/1222/c1002-1.html")

    monkeypatch.setattr(bot, "FETCH_FULLTEXT", True)
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)
    monkeypatch.setattr(bot, "robots_get", lambda _url, **_kw: resp)
    monkeypatch.setitem(bot._article_block, "world.people.com.cn", 0)

    out = bot.fetch_text({"real_link": "https://world.people.com.cn/n1/2026/1222/c1002-1.html"})
    assert "缅甸" in out
    assert "ç¼" not in out


def test_reader_links_decodes_utf8_without_header_charset(monkeypatch):
    title = "新华社仰光12月21日电 缅甸2026年农业项目启动"
    html = (
        f'<html><body>'
        f'<a href="/n1/2026/1222/c1002-1.html">{title}</a>'
        f'<a href="/n1/2026/1222/c1002-2.html">国际新闻第二条测试标题长一点</a>'
        f'<a href="/n1/2026/1222/c1002-3.html">国际新闻第三条测试标题长一点</a>'
        f"</body></html>"
    ).encode()
    resp = _make_response(html, content_type="text/html", url="https://r.jina.ai/https://world.people.com.cn/")
    monkeypatch.setattr(bot, "READER_FALLBACK", True)
    monkeypatch.setattr(bot.HTTP, "get", lambda *_a, **_kw: resp)

    links, decoded = bot._reader_links("https://world.people.com.cn/")
    assert links is not None and decoded is not None
    assert title in decoded
    assert "æ–°" not in decoded


def test_response_html_text_handles_header_charset_and_utf8_bom():
    bom_resp = _make_response(b"\xef\xbb\xbf<html><body>\xe6\x9f\xac\xe5\x9f\x94\xe5\xaf\xa8</body></html>", "text/html")
    assert bot._response_html_text(bom_resp) == "<html><body>柬埔寨</body></html>"

    latin_resp = _make_response("café".encode("latin-1"), "text/html; charset=ISO-8859-1")
    assert bot._response_html_text(latin_resp) == "café"
