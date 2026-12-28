import json
from xml.etree import ElementTree

import pytest
from build_site import build


def published(slug, title):
    return {
        "status": "published",
        "slug": slug,
        "title": title,
        "description": f"Public synopsis for {title}.",
        "seo_title": f"Read {title}",
        "author": "octascene",
        "author_name": "OctaScene",
        "author_bio": "Documentary production team.",
        "body": "## First step\n\n<script>Workspace example</script>\n\n## Next step\n\n[Learn](/learn/)",
        "categories": ["workflow"],
        "tags": ["film"],
        "related": ["guide-two"],
        "published_at": "2026-12-10",
        "modified_at": "2026-12-11",
        "featured_image": "timeline.jpg",
        "image_alt": "Illustrated editing timeline",
    }


def test_static_projection_metadata_rss_and_documentation(tmp_path):
    projection = tmp_path / "projection.json"
    projection.write_text(
        json.dumps(
            [published("guide-one", "Guide One"), published("guide-two", "Guide Two")]
        )
    )
    output = tmp_path / "site"
    report = build(output, projection)
    assert not [item for item in report if item["broken_links"] or item["missing_alt"]]
    article = (output / "blog/guide-one/index.html").read_text()
    assert "&lt;script&gt;" in article
    assert "BlogPosting" in article and "BreadcrumbList" in article
    assert "guide-two" in article and "timeline-480.webp" in article
    assert (output / "assets/timeline-480.webp").exists()
    for collection in ("category/workflow", "tag/film", "author/octascene", "search"):
        assert (output / "blog" / collection / "index.html").is_file()
    for page in ("getting-started", "privacy-account", "rendering-export"):
        assert (output / "docs" / page / "index.html").is_file()
    locs = [
        item.text
        for item in ElementTree.parse(output / "sitemap.xml")
        .getroot()
        .findall(".//{*}loc")
    ]
    assert "https://octascene.com/blog/guide-one/" in locs
    assert not any(
        item.endswith(
            (
                "/account",
                "/downloads",
                "/unsubscribe",
                "/privacy",
                "404.html",
            )
        )
        for item in locs
    )
    feed = ElementTree.parse(output / "blog/feed.xml")
    assert len(feed.findall(".//item")) == 2
    redirects = (output / "_redirects").read_text()
    assert "/documentation /docs/ 301" in redirects
    assert "/learn/getting-started/ /docs/getting-started/ 301" in redirects
    assert "/features.html /features 301" in redirects
    assert "/features/ /features 301" in redirects
    assert "https://octascene.com/features" in locs
    assert "https://octascene.com/features.html" not in locs
    assert "https://octascene.com/docs/" in locs
    assert 'href="/docs/"' in article
    assert "noindex" in (output / "404.html").read_text()
    headers = (output / "_headers").read_text()
    assert "/assets/*\n  ! Cache-Control\n" in headers
    assert "workers.dev/*\n  X-Robots-Tag: noindex" in headers
    assert not (output / "site_content").exists()


def test_invalid_projection_never_writes_public_output(tmp_path):
    projection = tmp_path / "projection.json"
    item = published("guide-one", "Guide One")
    for bad in (
        {**item, "status": "draft"},
        {**item, "slug": "../private"},
        {**item, "canonical": "https://example.test/"},
        {**item, "body": "![Unsafe](https://example.test/file.jpg)"},
        {**item, "body": "[Unsafe](https://example.test/file.jpg)"},
    ):
        projection.write_text(json.dumps([bad]))
        with pytest.raises(ValueError):
            build(tmp_path / "site", projection)
        assert not (tmp_path / "site").exists()


@pytest.mark.parametrize("profile", ["marketing", "staging"])
def test_static_launch_profiles_keep_fixture_controls_out(tmp_path, profile):
    output = tmp_path / "site"
    report = build(output, profile=profile)
    assert not [item for item in report if item["broken_links"] or item["missing_alt"]]
    assert not (output / "webacc.js").exists()
    for name in ("early-access", "account", "downloads", "unsubscribe"):
        html = (output / f"{name}.html").read_text()
        assert "<form" not in html
        assert "/api/webacc/" not in html
    early = (output / "early-access.html").read_text()
    assert "mailto:support@octascene.com" in early
    assert 'href="/account"' not in early
    sitemap = (output / "sitemap.xml").read_text()
    if profile == "staging":
        assert all(not page["indexed"] for page in report)
        assert "<loc>" not in sitemap
        assert "Disallow: /\n" in (output / "robots.txt").read_text()
        assert (
            'name="robots" content="noindex, nofollow"'
            in (output / "index.html").read_text()
        )
    else:
        assert "https://octascene.com/docs/" in sitemap
        assert "https://octascene.com/account" not in sitemap
