import web_reader


def test_kiripost_short_link_is_used_as_original_article_url():
    fragment = (
        '<div class="tgme_widget_message_text">'
        '<b>Headline</b><br/>'
        '<a href="https://kiripo.st/story123?x=1&amp;y=2">https://kiripo.st/story123</a>'
        '</div>'
    )

    assert web_reader._preferred_article_link(fragment, "kiripostmedia") == (
        "https://kiripo.st/story123?x=1&y=2"
    )


def test_kiripost_khmer_channel_uses_kiripost_article_domain():
    fragment = '<a href="https://kiripo.st/khmer-story">Article</a>'

    assert web_reader._preferred_article_link(fragment, "kiripostkhmer") == (
        "https://kiripo.st/khmer-story"
    )


def test_phnompenh_post_prefers_original_article_over_social_follow_link():
    fragment = (
        '<a href="https://phnompenhpost.com/national/story">Read more</a>'
        '<a href="https://thephnompenhpost.github.io/PhnomPenhPostMedia">Follow us</a>'
    )

    assert web_reader._preferred_article_link(fragment, "thephnompenhpost") == (
        "https://phnompenhpost.com/national/story"
    )


def test_unmapped_channel_keeps_telegram_post_as_fallback():
    fragment = '<a href="https://example.com/story">Article</a>'

    assert web_reader._preferred_article_link(fragment, "unmapped_channel") is None


def test_publisher_link_rejects_unapproved_subdomains_and_lookalike_domains():
    fragment = (
        '<a href="https://cdn.kiripo.st/image.jpg">Image</a>'
        '<a href="https://kiripo.st.evil.com/story">Lookalike</a>'
    )

    assert web_reader._preferred_article_link(fragment, "kiripostmedia") is None


def test_publisher_link_accepts_publisher_www_host():
    fragment = '<a href="https://www.phnompenhpost.com/national/story">Article</a>'

    assert web_reader._preferred_article_link(fragment, "thephnompenhpost") == (
        "https://www.phnompenhpost.com/national/story"
    )
