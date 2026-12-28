"""Build publishable static files. Only explicitly published article projections are accepted."""

import argparse
import json
import re
import shutil
import tempfile
from collections import Counter
from datetime import date, datetime, timezone
from email.utils import format_datetime
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
from xml.etree.ElementTree import Element, SubElement, tostring

from indexnow import MARKETING_ENTRY_ROUTES, inventory, verification_configuration
from markdown_it import MarkdownIt
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://octascene.com"
YOUTUBE = "https://www.youtube.com/@octascene"
ORGANIZATION_ID = SITE + "/#organization"
PUBLIC_HOSTS = {"octascene.com", "www.octascene.com"}
DEFAULT_SHARE_IMAGE = "/assets/hero-left-social.jpg"
SHARE_SIZE = (600, 315)
NOT_FOUND_PATH = "/not-found"
ANALYTICS_IDS = {
    "cloudflare_token": r"[a-f0-9]{32}",
    "ga4_measurement_id": r"G-[A-Z0-9]{5,24}",
}
KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
PRIVATE = {
    "account.html",
    "downloads.html",
    "privacy.html",
    "terms.html",
    "unsubscribe.html",
    "404.html",
}
MENU = (
    ("/", "Home"),
    ("/features", "Features"),
    ("/showcase", "Showcase"),
    ("/roadmap", "Roadmap"),
    ("/blog/", "Blog"),
    ("/docs/", "Documentation"),
    ("/early-access", "Early Access"),
    ("/downloads", "Downloads"),
    ("/account", "My Account"),
)
DESCRIPTIONS = {
    "index.html": "Plan a long-form documentary in OctaScene, from scripts and storyboards to narration timing, media review, editing and local export.",
    "features.html": "Explore OctaScene tools for script organization, storyboard decisions, narration timing, shot review, timeline validation and local export.",
    "roadmap.html": "See what OctaScene is building for documentary creators, including the current production workflow, controlled Creator Beta and longer-term plans.",
    "showcase.html": "Browse illustrated documentary scenes and a sample timeline that show how shot alternatives, narration and edits fit into the OctaScene workflow.",
    "early-access.html": "Learn how to request early access to the controlled OctaScene Creator Beta by email and what to expect from the invitation review.",
    "account.html": "Verify an email address and manage access, devices and privacy preferences.",
    "downloads.html": "Review installer access and find compatible releases when qualification is complete.",
    "guide.html": "Find documentation for planning, editing and exporting a documentary in OctaScene.",
    "unsubscribe.html": "Remove your optional newsletter subscription with a private token.",
    "privacy.html": "Review candidate disclosures for the OctaScene account service and optional usage analytics.",
    "terms.html": "Review candidate Creator Beta access terms.",
    "project-script.html": "Organize long-form scripts with chapters and a project structure that connects narration, scene planning, source media and revision notes.",
    "narration.html": "Plan documentary narration, compare pacing and align spoken sections with scene and shot timing before preparing the audio for the edit.",
    "director.html": "Turn documentary story beats into a reviewable shot plan and use direction notes to compare how individual scenes serve the larger story.",
    "generation-review.html": "Compare shot alternatives, choose approved source media and review generated results from supported providers before adding them to an edit.",
    "timeline-validation.html": "Review documentary scene timing, media coverage and missing assets before export, with checks that bring production gaps into view.",
    "reliability-export.html": "Review project recovery, local export preparation and cost records for documentary productions, including what to verify before delivery.",
}
REDIRECTS = {
    "/guide": "/docs/",
    "/guide.html": "/docs/",
    "/learn": "/docs/",
    "/learn/": "/docs/",
    "/learn/index.html": "/docs/",
    "/documentation": "/docs/",
    "/documentation/": "/docs/",
    "/documentation/index.html": "/docs/",
    "/news/": "/blog/",
}
ASSET_REDIRECTS = {
    "/favicon.ico": "/assets/favicon-64.png",
    "/assets/favicon-180.png": "/assets/favicon-64.png",
    "/assets/favicon.png": "/assets/favicon-64.png",
    "/assets/logo.png": "/assets/logo-current.png",
}
ACCOUNT_PREVIEW = {
    "/early-access": (
        "Early Access",
        DESCRIPTIONS["early-access.html"],
        (
            "<p>Request early access by email. Creator Beta invitations are reviewed before account and installer access become available.</p>"
            '<p><a class="primary-button" href="mailto:support@octascene.com?subject=OctaScene%20Early%20Access">Request early access by email</a></p>'
        ),
    ),
    "/account": (
        "Account availability",
        "Learn about the OctaScene Creator Beta account service.",
        '<p>Customer sign-in opens after the account service is qualified.</p><p><a href="/early-access">Explore early access</a></p>',
    ),
    "/downloads": (
        "Download availability",
        "Check the status of OctaScene Creator Beta downloads.",
        '<p>Qualified installers will be available to eligible Creator Beta accounts.</p><p><a href="/early-access">Explore early access</a></p>',
    ),
    "/unsubscribe": (
        "Newsletter preference",
        "Learn about OctaScene newsletter availability.",
        '<p>Newsletter subscriptions are unavailable. <a href="mailto:support@octascene.com">Contact support</a> for help.</p>',
    ),
}
CMS_ASSETS = {
    "hero-left.jpg",
    "hero-right.jpg",
    "timeline.jpg",
    *(f"scene-{i}.jpg" for i in range(1, 6)),
}
ASSET_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".svg", ".ico", ".avif", ".woff2"}


def slug(value):
    if not isinstance(value, str) or len(value) > 80 or not KEY.fullmatch(value):
        raise ValueError("Invalid editorial identifier")
    return value


def url(route):
    if (
        not isinstance(route, str)
        or not route.startswith("/")
        or route.startswith("//")
    ):
        raise ValueError("Canonical and internal routes must be local")
    parts = urlsplit(route)
    if (
        parts.scheme
        or parts.netloc
        or parts.query
        or parts.fragment
        or any(segment in {".", ".."} for segment in unquote(parts.path).split("/"))
        or not re.fullmatch(r"/[a-z0-9/._-]*", route)
    ):
        raise ValueError("Invalid internal route")
    return route


def canonical_path(path):
    if path.startswith("/learn/"):
        return "/docs/" + path.removeprefix("/learn/")
    if path in REDIRECTS:
        return REDIRECTS[path]
    if path.endswith("/index.html"):
        return path.removesuffix("index.html")
    return path if path == "/404.html" else path.removesuffix(".html")


def internal_link(href, route):
    resolved = urlsplit(urljoin(SITE + route, href))
    if resolved.scheme in {"http", "https"} and resolved.netloc in PUBLIC_HOSTS:
        return resolved
    return None


def canonicalize_links(html, route, redirects):
    def replace(match):
        href = unescape(match[3])
        if href.startswith(("#", "?")):
            return match[0]
        link = internal_link(href, route)
        if link is None:
            return match[0]
        path = redirects.get(link.path, link.path)
        target = urlunsplit(("", "", path, link.query, link.fragment))
        return match[1] + match[2] + escape(target, quote=True) + match[2]

    return re.sub(r"""(<a\b[^>]*?\s+href=)(["'])(.*?)\2""", replace, html, flags=re.IGNORECASE)


def schema(value):
    return (
        '<script type="application/ld+json">'
        + json.dumps(value, ensure_ascii=True).replace("<", "\\u003c")
        + "</script>"
    )


def safe_markdown(body):
    markdown = MarkdownIt("commonmark", {"html": False, "linkify": False})
    tokens = markdown.parse(body)
    contents = []
    used = set()
    levels = []
    heading_tag = ""
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            source_level = int(token.tag[1:])
            while levels and levels[-1] >= source_level:
                levels.pop()
            levels.append(source_level)
            heading_tag = f"h{min(6, 1 + len(levels))}"
            token.tag = heading_tag
            heading = tokens[index + 1].content
            base = re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-") or "section"
            anchor = base
            suffix = 2
            while anchor in used:
                anchor = f"{base}-{suffix}"
                suffix += 1
            used.add(anchor)
            token.attrSet("id", anchor)
            if token.tag in {"h2", "h3"}:
                contents.append((anchor, heading))
        elif token.type == "heading_close":
            token.tag = heading_tag
        for child in token.children or []:
            if child.type == "image":
                source = child.attrGet("src") or ""
                if (
                    not source.startswith("/assets/")
                    or source.removeprefix("/assets/") not in CMS_ASSETS
                    or not child.content.strip()
                ):
                    raise ValueError(
                        "Markdown images require approved public assets and alt text"
                    )
                child.attrSet("loading", "lazy")
                child.attrSet("decoding", "async")
            if child.type == "link_open":
                address = child.attrGet("href") or ""
                if address.startswith("#"):
                    if not re.fullmatch(r"#[a-z0-9-]+", address):
                        raise ValueError("Invalid Markdown section link")
                else:
                    link = urlsplit(address)
                    if link.scheme or link.netloc or (link.fragment and not KEY.fullmatch(link.fragment)):
                        raise ValueError("Invalid Markdown section link")
                    child.attrSet("href", urlunsplit(("", "", url(link.path), link.query, link.fragment)))
    return markdown.renderer.render(tokens, markdown.options, {}), contents


def crumbs(items):
    links = []
    parts = []
    for index, (route, title) in enumerate(items, 1):
        links.append(f'<li><a href="{url(route)}">{escape(title)}</a></li>')
        parts.append(
            {
                "@type": "ListItem",
                "position": index,
                "name": title,
                "item": SITE + route,
            }
        )
    return (
        '<nav class="content-crumbs" aria-label="Breadcrumb"><ol>'
        + "".join(links)
        + "</ol></nav>",
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": parts,
        },
    )


def header(*, marketing=False):
    links = "".join(
        f'<a href="{route}">{escape(title)}</a>'
        for route, title in MENU
        if not marketing or route not in {"/account", "/downloads"}
    )
    return (
        '<header class="site-header webacc-header"><a class="brand" href="/"><img src="/assets/logo-current.png" '
        'alt="" width="36" height="36">OctaScene</a><nav aria-label="Primary navigation">'
        + links
        + "</nav></header>"
    )


def youtube_link(label):
    return f'<a href="{YOUTUBE}" rel="noreferrer">{escape(label)}</a>'


def footer(preferences=""):
    return (
        '<footer class="webacc-footer"><a href="/">OctaScene</a><nav aria-label="Resources">'
        '<a href="/docs/">Documentation</a><a href="/blog/feed.xml">RSS</a>'
        + youtube_link("YouTube")
        + '<a href="mailto:support@octascene.com">Support</a><a href="/privacy">Privacy draft</a>'
        '<a href="/terms">Terms draft</a></nav>'
        '<a href="mailto:support@octascene.com?subject=OctaScene%20Early%20Access">Email us about early access</a>'
        + preferences
        + "</footer>"
    )


def read_analytics(path, profile):
    if path is None:
        return {}
    if profile != "marketing":
        raise ValueError(
            "Analytics configuration is only accepted by the marketing profile"
        )
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or data.keys() - (
        ANALYTICS_IDS.keys() | {"production_enabled"}
    ):
        raise ValueError("Unknown website analytics settings")
    production_enabled = data.get("production_enabled", False)
    if not isinstance(production_enabled, bool):
        raise TypeError("Website analytics production_enabled must be true or false")
    enabled = {}
    for name, pattern in ANALYTICS_IDS.items():
        identifier = data.get(name)
        if identifier is None:
            continue
        if not isinstance(identifier, str) or not re.fullmatch(pattern, identifier):
            raise ValueError(f"Invalid website analytics setting: {name}")
        enabled[name] = identifier
    return enabled if production_enabled else {}


def analytics_preferences(route, enabled):
    cloudflare = enabled.get("cloudflare_token", "")
    google = enabled.get("ga4_measurement_id", "")
    providers = " and ".join(
        name
        for name, identifier in (
            ("Cloudflare Web Analytics", cloudflare),
            ("Google Analytics", google),
        )
        if identifier
    )
    return (
        f'<details class="website-analytics" data-route="{route}" '
        f'data-cloudflare="{cloudflare}" data-ga4="{google}" hidden>'
        "<summary>Website analytics preferences</summary>"
        f"<p>Allow optional measurement of public pages with {providers}? "
        "This choice applies to this browser and is separate from desktop analytics.</p>"
        '<div class="analytics-actions"><button type="button" data-allow>Allow analytics</button>'
        '<button type="button" data-decline>Keep analytics off</button></div>'
        '<p role="status"></p></details>'
        '<script src="/website-analytics.js" defer></script>'
    )


def metadata(
    title,
    description,
    canonical,
    image=DEFAULT_SHARE_IMAGE,
    *,
    private=False,
    article=False,
    social_title=None,
    social_description=None,
):
    card = "article" if article else "website"
    social_title = social_title or title
    social_description = social_description or description
    image_url = SITE + url(image)
    values = "".join(
        f'<meta property="og:{name}" content="{escape(value, quote=True)}">'
        for name, value in (
            ("type", card),
            ("title", social_title),
            ("description", social_description),
            ("url", SITE + url(canonical)),
            ("image", image_url),
            ("image:type", "image/jpeg"),
            ("image:width", str(SHARE_SIZE[0])),
            ("image:height", str(SHARE_SIZE[1])),
        )
    )
    return (
        f'<meta name="description" content="{escape(description, quote=True)}">'
        f'<link rel="canonical" href="{SITE}{canonical}">{values}'
        '<meta name="twitter:card" content="summary_large_image">'
        f'<meta name="twitter:title" content="{escape(social_title, quote=True)}">'
        f'<meta name="twitter:description" content="{escape(social_description, quote=True)}">'
        f'<meta name="twitter:image" content="{escape(image_url, quote=True)}">'
        '<link rel="alternate" type="application/rss+xml" title="OctaScene Blog" href="/blog/feed.xml">'
        + ('<meta name="robots" content="noindex, nofollow">' if private else "")
    )


def page(
    route,
    title,
    description,
    body,
    *,
    trail=(),
    data=(),
    image=DEFAULT_SHARE_IMAGE,
    private=False,
    canonical=None,
    social_title=None,
    social_description=None,
):
    canonical = canonical or route
    crumb_html, crumb_schema = crumbs(trail)
    markup = [*data]
    if trail and not private:
        markup.append(crumb_schema)
    head = metadata(
        title, description, canonical, image, private=private,
        article=any(item.get("@type") == "BlogPosting" for item in data),
        social_title=social_title, social_description=social_description,
    )
    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · OctaScene</title>{head}
<link rel="stylesheet" href="/styles.css"><link rel="stylesheet" href="/webacc.css"><link rel="stylesheet" href="/content.css">
<link rel="icon" href="/assets/favicon-64.png">{"".join(map(schema, markup))}
</head><body>{header()}<main class="webacc-main content-main">{crumb_html}<h1>{escape(title)}</h1>{body}</main>
{footer()}<script src="/content.js" defer></script></body></html>
"""


class Inventory(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.in_title = False
        self.title_count = 0
        self.descriptions = []
        self.canonicals = []
        self.social = {}
        self.language = None
        self.headings = []
        self.schema_data = []
        self.noindex = False
        self.missing_alt = 0
        self.links = []
        self.ids = set()
        self.schemas = []
        self.in_schema = False

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "html":
            self.language = attrs.get("lang")
        if tag == "title":
            self.in_title = True
            self.title_count += 1
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.headings.append(int(tag[1]))
        if tag == "meta":
            name = attrs.get("name", "").lower()
            property_name = attrs.get("property", "").lower()
            if name == "description":
                self.descriptions.append(attrs.get("content"))
            if name == "robots":
                self.noindex |= "noindex" in (attrs.get("content") or "").lower()
            if property_name.startswith("og:") or name.startswith("twitter:"):
                self.social.setdefault(property_name or name, []).append(attrs.get("content"))
        if tag == "link" and "canonical" in attrs.get("rel", "").lower().split():
            self.canonicals.append(attrs.get("href"))
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "img" and "alt" not in attrs:
            self.missing_alt += 1
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self.in_schema = True

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "script":
            self.in_schema = False

    def handle_data(self, text):
        if self.in_title:
            self.title += text.strip()
        if self.in_schema:
            data = json.loads(text)
            self.schemas.append(data["@type"])
            self.schema_data.append(data)

    @property
    def description(self):
        return self.descriptions[0] if self.descriptions else None

    @property
    def canonical(self):
        return self.canonicals[0] if self.canonicals else None


def route_file(route):
    if route.endswith("/"):
        return route.lstrip("/") + "index.html"
    return route.lstrip("/") + ("" if route.endswith(".html") else ".html")


def route_for(path):
    return canonical_path("/" + path)


def listing(title, description, route, entries, *, groups=(), published=False):
    scope = "articles" if published else "guides"
    controls = (
        f'<form data-search><label for="content-search">Search {scope}</label>'
        '<input id="content-search" type="search" maxlength="100">'
        '<button type="reset">Clear search</button></form><p role="status" data-count></p>'
    )
    links = "".join(
        f'<a href="{url(path)}">{escape(label)}</a>' for path, label in groups
    )
    cards = []
    for entry in entries:
        topic = " · ".join(entry.get("categories", []))
        words = " ".join(
            [
                entry["title"],
                entry["description"],
                topic,
                *entry.get("tags", []),
                entry.get("author_name", ""),
            ]
        )
        cards.append(
            f'<li data-result data-search-text="{escape(words, quote=True)}"><h2><a href="{entry["route"]}">'
            f"{escape(entry['title'])}</a></h2><p>{escape(entry['description'])}</p>"
            + (f"<small>{escape(topic)}</small>" if topic else "")
            + "</li>"
        )
    empty = (
        "<p data-empty"
        + (" hidden" if cards else "")
        + f">No {scope} match this view.</p>"
    )
    body = (
        f'<p class="webacc-lead">{escape(description)}</p>'
        + (
            f'<nav class="content-topics" aria-label="Topics">{links}</nav>'
            if links
            else ""
        )
        + controls
        + '<ul class="content-list">'
        + "".join(cards)
        + "</ul>"
        + empty
        + '<button type="button" data-more hidden>Show more</button>'
    )
    trail = [("/", "Home")]
    if route.startswith("/blog/") and route != "/blog/":
        trail.append(("/blog/", "Blog"))
    return page(
        route,
        title,
        description,
        body,
        trail=[*trail, (route, title)],
        private=route == "/blog/search/",
    )


def approved_articles(projection):
    if projection is None:
        return []
    payload = json.loads(projection.read_text())
    if not isinstance(payload, list) or len(payload) > 1000:
        raise ValueError("Published article projection must be a bounded list")
    items = []
    identifiers = set()
    for record in payload:
        if record["status"] != "published":
            raise ValueError("Only published article revisions may enter public output")
        identifier = slug(record["slug"])
        if identifier in identifiers:
            raise ValueError("Duplicate article identifier")
        identifiers.add(identifier)
        for key in ("title", "description", "seo_title", "author_name", "body"):
            if not isinstance(record[key], str) or not record[key].strip():
                raise ValueError(f"Required article field {key}")
        for key in ("published_at", "modified_at"):
            date.fromisoformat(record[key])
        for key in ("featured_image", "social_image"):
            if record.get(key) and record[key] not in CMS_ASSETS:
                raise ValueError("Unapproved public image")
        if record.get("featured_image") and not record.get("image_alt", "").strip():
            raise ValueError("Featured image requires alternative text")
        for field in ("categories", "tags", "related"):
            if not isinstance(record[field], list):
                raise TypeError("Invalid editorial taxonomy")
            for value in record[field]:
                slug(value)
        slug(record["author"])
        route = f"/blog/{identifier}/"
        canonical = url(record.get("canonical") or route)
        if canonical != route:
            raise ValueError("Article canonical must match its public route")
        items.append({**record, "route": route})
    return sorted(
        items, key=lambda item: (item["published_at"], item["slug"]), reverse=True
    )


def share_image(asset):
    return f"/assets/{Path(asset).stem}-social.jpg"


def responsive_image(asset, alt, css_class="", *, priority=False):
    stem = Path(asset).stem
    loading = 'fetchpriority="high"' if priority else 'loading="lazy"'
    return (
        f'<img class="{css_class}" src="/assets/{stem}-960.webp" srcset="/assets/{stem}-480.webp 480w, '
        f'/assets/{stem}-960.webp 960w" sizes="(max-width: 640px) 90vw, 960px" '
        f'alt="{escape(alt, quote=True)}" width="960" height="540" {loading} decoding="async">'
    )


def article_html(article, entries):
    body, toc = safe_markdown(article["body"])
    route = article["route"]
    title = article["title"]
    photo = article.get("featured_image")
    image = share_image(article.get("social_image") or photo or "hero-left.jpg")
    social = article.get("social_title") or article["seo_title"]
    social_desc = article.get("social_description") or article["description"]
    author_url = f"/blog/author/{article['author']}/"
    details = (
        f'<p class="content-byline"><a href="{author_url}">{escape(article["author_name"])}</a> · '
        f'<time datetime="{article["published_at"]}">{article["published_at"]}</time> · '
        f"Updated {article['modified_at']} · {max(1, (len(article['body'].split()) + 219) // 220)} min read</p>"
    )
    for key, label in (("categories", "category"), ("tags", "tag")):
        details += (
            '<p class="content-topics">'
            + "".join(
                f'<a href="/blog/{label}/{topic}/">{escape(topic.replace("-", " ").title())}</a>'
                for topic in article[key]
            )
            + "</p>"
        )
    if photo:
        details += responsive_image(photo, article["image_alt"], "content-featured", priority=True)
    if len(toc) > 1:
        details += (
            '<nav aria-label="Article contents"><ul>'
            + "".join(
                f'<li><a href="#{anchor}">{escape(heading)}</a></li>'
                for anchor, heading in toc
            )
            + "</ul></nav>"
        )
    related = [
        entry
        for entry in entries
        if entry["slug"] in article["related"] and entry["slug"] != article["slug"]
    ]
    related_html = ""
    if related:
        related_html = (
            "<aside><h2>Related articles</h2><ul>"
            + "".join(
                f'<li><a href="{entry["route"]}">{escape(entry["title"])}</a></li>'
                for entry in related
            )
            + "</ul></aside>"
        )
    data = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "headline": title,
        "description": article["description"],
        "mainEntityOfPage": SITE + route,
        "datePublished": article["published_at"],
        "dateModified": article["modified_at"],
        "image": SITE + image,
        "publisher": {"@id": ORGANIZATION_ID},
        "author": {
            "@type": "Organization" if article["author"] == "octascene" else "Person",
            "name": article["author_name"],
            "url": SITE + author_url,
        },
    }
    result = page(
        route,
        title,
        article["description"],
        f"<article>{details}{body}</article>{related_html}"
        '<p><a class="primary-button" href="/early-access">Explore early access</a></p>',
        trail=[("/", "Home"), ("/blog/", "Blog"), (route, title)],
        data=[data],
        image=image,
        social_title=social,
        social_description=social_desc,
    )
    start, end = result.index("<title>"), result.index("</title>")
    return result[:start] + f"<title>{escape(article['seo_title'])}" + result[end:]


def learn_pages(*, marketing=False):
    topics = json.loads((ROOT / "site_content/learn.json").read_text())
    entries = [{**item, "route": f"/docs/{slug(item['slug'])}/"} for item in topics]
    first_in_category = {}
    for item in entries:
        first_in_category.setdefault(slug(item["categories"][0]), item)
    landing = listing(
        "Learning center",
        "Explore OctaScene guides for organizing documentary scripts, planning shots, reviewing narration and media, and checking a local export.",
        "/docs/",
        entries,
    )
    hierarchy = (
        '<nav class="content-topics" aria-label="Learning sections">'
        + "".join(
            f'<a href="{item["route"]}">{escape(item["title"] if category == "start" else category.replace("-", " ").title())}</a>'
            for category, item in first_in_category.items()
        )
        + "</nav>"
    )
    yield (
        "/docs/",
        landing.replace(
            "<form data-search>",
            hierarchy
            + "<p>"
            + youtube_link("OctaScene on YouTube")
            + "</p><form data-search>",
            1,
        ),
    )
    for index, item in enumerate(entries):
        source = item.get("public_body", item["body"]) if marketing else item["body"]
        body, _ = safe_markdown(source)
        navigation = (
            '<nav class="content-topics" aria-label="Previous and next guides">'
        )
        for neighbor, label in ((index - 1, "Previous"), (index + 1, "Next")):
            if 0 <= neighbor < len(entries):
                entry = entries[neighbor]
                navigation += (
                    f'<a href="{entry["route"]}">{label} · {escape(entry["title"])}</a>'
                )
        navigation += "</nav>"
        related = [
            entry for entry in entries if entry["slug"] in item.get("related", ())
        ]
        links = "".join(
            f'<li><a href="{entry["route"]}">{escape(entry["title"])}</a></li>'
            for entry in related
        )
        yield (
            item["route"],
            page(
                item["route"],
                item["title"],
                item["description"],
                f'<p class="webacc-lead">{escape(item["description"])}</p><article>{body}</article>'
                + (
                    f"<aside><h2>Related guides</h2><ul>{links}</ul></aside>"
                    if links
                    else ""
                )
                + navigation,
                trail=[
                    ("/", "Home"),
                    ("/docs/", "Learn"),
                    (item["route"], item["title"]),
                ],
            ),
        )


def rss(entries):
    root = Element("rss", version="2.0")
    channel = SubElement(root, "channel")
    for key, value in (
        ("title", "OctaScene Blog"),
        ("link", SITE + "/blog/"),
        ("description", "OctaScene documentary production articles"),
    ):
        SubElement(channel, key).text = value
    for entry in entries[:50]:
        item = SubElement(channel, "item")
        published = datetime.fromisoformat(entry["published_at"]).replace(
            tzinfo=timezone.utc
        )
        for key, value in (
            ("title", entry["title"]),
            ("link", SITE + entry["route"]),
            ("guid", SITE + entry["route"]),
            ("description", entry["description"]),
            ("pubDate", format_datetime(published, usegmt=True)),
        ):
            SubElement(item, key).text = value
    return tostring(root, encoding="utf-8", xml_declaration=True)


def check_pages(pages, redirects, assets, *, preview=False):
    info = {}
    for route, html in pages.items():
        parsed = Inventory()
        parsed.feed(html)
        info[route] = parsed
    counts_title = Counter(entry.title for entry in info.values())
    counts_desc = Counter(entry.description for entry in info.values())
    report = []
    for route, item in sorted(info.items()):
        broken = set()
        redirect_links = set()
        for href in item.links:
            parts = internal_link(href, route)
            if parts is None:
                continue
            target = redirects.get(parts.path, parts.path)
            if parts.path != target or parts.scheme != "https" or parts.netloc != "octascene.com":
                redirect_links.add(href)
            destination = info.get(target)
            if destination is None and target not in assets:
                broken.add(href)
            if destination is not None and parts.fragment and unquote(parts.fragment) not in destination.ids:
                broken.add(href)
        canonical = item.canonicals == [SITE + route]
        report.append(
            {
                "route": route,
                "title": item.title,
                "title_count": item.title_count,
                "description": item.description,
                "description_count": len(item.descriptions),
                "has_description": bool((item.description or "").strip()),
                "language": item.language,
                "headings": item.headings,
                "social_metadata": item.social,
                "duplicate_title": bool(item.title and counts_title[item.title] > 1),
                "duplicate_description": bool(
                    item.description and counts_desc[item.description] > 1
                ),
                "missing_alt": item.missing_alt,
                "broken_links": sorted(broken),
                "redirect_links": sorted(redirect_links),
                "canonical_count": len(item.canonicals),
                "noindex": item.noindex,
                "canonical": item.canonical,
                "canonical_consistent": canonical,
                "indexed": canonical and not item.noindex and not preview,
                "structured_data": item.schemas,
                "schema": item.schema_data,
            }
        )
    return report


def copy_assets(output, *, fixture, share_assets):
    for name in (
        "styles.css",
        "features.css",
        "webacc.css",
        "webacc.js",
        "script.js",
        "content.css",
        "content.js",
    ):
        if name != "webacc.js" or fixture:
            shutil.copyfile(ROOT / name, output / name)
    target = output / "assets"
    target.mkdir()
    for asset in (ROOT / "assets").iterdir():
        if (
            asset.is_file()
            and not asset.is_symlink()
            and asset.suffix.lower() in ASSET_EXTENSIONS
        ):
            shutil.copyfile(asset, target / asset.name)
        if asset.name in CMS_ASSETS and not asset.is_symlink():
            with Image.open(asset) as original:
                for width in (480, 960):
                    derivative = ImageOps.fit(
                        ImageOps.exif_transpose(original).convert("RGB"),
                        (width, width * 9 // 16),
                    )
                    derivative.save(
                        target / f"{asset.stem}-{width}.webp",
                        "WEBP",
                        quality=78,
                        method=4,
                    )
                if asset.name in share_assets:
                    share = ImageOps.fit(
                        ImageOps.exif_transpose(original).convert("RGB"),
                        SHARE_SIZE,
                        Image.Resampling.LANCZOS,
                    )
                    share.save(
                        output / share_image(asset.name).lstrip("/"),
                        "JPEG",
                        quality=83,
                        optimize=True,
                    )
    with Image.open(target / "logo-current.png") as logo:
        logo.resize((192, 192), Image.Resampling.LANCZOS).save(target / "logo-192.png", optimize=True)


def build(
    output,
    projection=None,
    *,
    profile="fixture",
    analytics_config=None,
    indexnow_config=None,
    approve_indexnow_verification=False,
):
    if profile not in {"fixture", "marketing", "staging"}:
        raise ValueError("Unknown website build profile")
    fixture = profile == "fixture"
    preview = profile == "staging"
    enabled_analytics = read_analytics(analytics_config, profile)
    indexnow = verification_configuration(
        indexnow_config, profile, approve_indexnow_verification
    )
    redirects = dict(REDIRECTS)
    entries = approved_articles(projection)
    pages = {}
    for source in [*ROOT.glob("*.html"), *(ROOT / "features").glob("*.html")]:
        relative = source.relative_to(ROOT).as_posix()
        route = route_for(relative)
        if relative == "guide.html":
            continue
        redirects["/" + relative] = route
        if not route.endswith("/"):
            redirects[route + "/"] = route
        if not fixture and route in ACCOUNT_PREVIEW:
            title, description, body = ACCOUNT_PREVIEW[route]
            pages[route] = page(
                route, title, description, body, private=source.name in PRIVATE
            )
            continue
        html = source.read_text()
        parsed = Inventory()
        parsed.feed(html)
        existing = re.compile(
            r'<(?:meta|link)\b[^>]*(?:property="og:[^"]*"|name="(?:description|robots|twitter:[^"]+)"|rel="canonical")[^>]*>',
            re.IGNORECASE,
        )
        html = existing.sub("", html)
        description = DESCRIPTIONS[source.name]
        extra = "" if re.search(r'<link\b[^>]*rel="icon"', html, re.IGNORECASE) else (
            '<link rel="icon" href="/assets/favicon-64.png" sizes="64x64" type="image/png">'
        )
        if route == "/":
            extra += schema(
                {
                    "@context": "https://schema.org",
                    "@type": "Organization",
                    "@id": ORGANIZATION_ID,
                    "name": "OctaScene",
                    "url": SITE + "/",
                    "logo": {"@type": "ImageObject", "url": SITE + "/assets/logo-192.png", "width": 192, "height": 192},
                    "sameAs": [YOUTUBE],
                }
            )
            extra += schema(
                {
                    "@context": "https://schema.org",
                    "@type": "WebSite",
                    "@id": SITE + "/#website",
                    "name": "OctaScene",
                    "url": SITE + "/",
                    "publisher": {"@id": ORGANIZATION_ID},
                }
            )
        if route == "/features":
            extra += schema(
                {
                    "@context": "https://schema.org",
                    "@type": "SoftwareApplication",
                    "name": "OctaScene",
                    "applicationCategory": "MultimediaApplication",
                    "url": SITE + route,
                    "publisher": {"@id": ORGANIZATION_ID},
                    "description": description,
                }
            )
        extra += metadata(
            parsed.title,
            description,
            route,
            private=source.name in PRIVATE,
        )
        html = html.replace("</head>", extra + "</head>")
        if "Primary navigation" in html:
            html = re.sub(
                r'<header class="site-header webacc-header">.*?</header>',
                header(),
                html,
                count=1,
                flags=re.DOTALL,
            )
        if route == "/showcase":
            html = re.sub(
                r'<img src="assets/([a-z0-9-]+\.jpg)" alt="([^"]*)">',
                lambda match: responsive_image(match[1], match[2]),
                html,
            )
        if '<footer class="webacc-footer">' in html:
            html = re.sub(
                r'<footer class="webacc-footer">.*?</footer>',
                lambda _match: footer(),
                html,
                count=1,
                flags=re.DOTALL,
            )
        else:
            if 'href="webacc.css"' not in html:
                html = html.replace(
                    "</head>", '<link rel="stylesheet" href="/webacc.css"></head>'
                )
            html = html.replace("</body>", footer() + "</body>")
        pages[route] = html

    topics = {}
    for entry in entries:
        for field, kind in (
            ("categories", "category"),
            ("tags", "tag"),
            ("author", "author"),
        ):
            for value in [entry[field]] if field == "author" else entry[field]:
                topics.setdefault((kind, value), []).append(entry)
        pages[entry["route"]] = article_html(entry, entries)
    topic_links = []
    for (kind, value), items in sorted(topics.items()):
        title = (
            items[0]["author_name"]
            if kind == "author"
            else value.replace("-", " ").title()
        )
        route = f"/blog/{kind}/{value}/"
        topic_links.append((route, title))
        byline = (
            f"by {title}"
            if kind == "author"
            else f"tagged {title}"
            if kind == "tag"
            else f"about {title}"
        )
        description = f"Browse OctaScene articles {byline} and find practical reading for the next step in your documentary workflow."
        if kind == "author" and items[0].get("author_bio"):
            description += " " + items[0]["author_bio"]
        pages[route] = listing(
            f"{title} · {kind.title()}", description, route, items, published=True
        )
    pages["/blog/"] = listing(
        "Blog",
        "Read OctaScene articles on documentary production, including script and storyboard planning, media review, local editing and export.",
        "/blog/",
        entries,
        groups=[("/blog/search/", "Search"), *topic_links],
        published=True,
    )
    pages["/blog/search/"] = listing(
        "Search articles",
        "Find an article by topic, title or author.",
        "/blog/search/",
        entries,
        published=True,
    )
    guides = dict(learn_pages(marketing=not fixture))
    pages.update(guides)
    for route in guides:
        legacy = route.replace("/docs/", "/learn/", 1)
        redirects[legacy] = route
        redirects[legacy.rstrip("/")] = route
        redirects[legacy + "index.html"] = route
    for route in pages:
        if route != "/" and route.endswith("/"):
            redirects[route.rstrip("/")] = route
            redirects[route + "index.html"] = route
    pages["/404.html"] = page(
        "/404.html",
        "Page not found",
        "Find another page on the OctaScene website.",
        '<p><a href="/">Go to the homepage</a> or <a href="/docs/">browse guides</a>.</p>',
        private=True,
    )

    analytics_routes = (
        MARKETING_ENTRY_ROUTES
        | guides.keys()
        | {article["route"] for article in entries}
    )
    output = output.resolve()
    if output.exists():
        raise ValueError("Build output must be a new directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=output.parent, prefix=".octascene-build-"
    ) as temporary:
        staged = Path(temporary) / "site"
        staged.mkdir()
        share_assets = {"hero-left.jpg"} | {
            article.get("social_image") or article.get("featured_image") or "hero-left.jpg"
            for article in entries
        }
        copy_assets(staged, fixture=fixture, share_assets=share_assets)
        if enabled_analytics:
            shutil.copyfile(
                ROOT / "site_content/website-analytics.js",
                staged / "website-analytics.js",
            )
        for route, html in pages.items():
            if (
                enabled_analytics
                and route in analytics_routes
                and 'name="robots"' not in html
            ):
                html = html.replace(
                    footer(), footer(analytics_preferences(route, enabled_analytics)), 1
                )
            html = canonicalize_links(html, route, redirects | ASSET_REDIRECTS)
            if not fixture:
                html = html.replace(header(), header(marketing=True))
            if preview and 'name="robots"' not in html:
                html = html.replace(
                    "</head>", '<meta name="robots" content="noindex, nofollow"></head>'
                )
            pages[route] = html
            path = staged / route_file(route)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(html)
        (staged / "blog/feed.xml").write_bytes(rss(entries))
        assets = {"/" + str(file.relative_to(staged)) for file in staged.rglob("*") if file.is_file()}
        report = check_pages(pages, redirects | ASSET_REDIRECTS, assets, preview=preview)
        root = Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
        for entry in report:
            if entry["indexed"]:
                SubElement(SubElement(root, "url"), "loc").text = SITE + entry["route"]
        (staged / "sitemap.xml").write_bytes(
            tostring(root, encoding="utf-8", xml_declaration=True)
        )
        robots = (
            "User-agent: *\nDisallow: /\n"
            if preview
            else f"User-agent: *\nDisallow: /api/\nDisallow: /admin/\nSitemap: {SITE}/sitemap.xml\n"
        )
        (staged / "robots.txt").write_text(robots)
        for old, new in redirects.items():
            if new not in pages or old in pages:
                raise ValueError("Invalid static redirect")
        if any(
            not (staged / new.lstrip("/")).is_file() for new in ASSET_REDIRECTS.values()
        ):
            raise ValueError("Missing static asset redirect destination")
        all_redirects = redirects | ASSET_REDIRECTS | {"/404": NOT_FOUND_PATH, "/404.html": NOT_FOUND_PATH}
        if NOT_FOUND_PATH in pages or NOT_FOUND_PATH in all_redirects or len(all_redirects) > 2000:
            raise ValueError("Invalid static redirect manifest")
        (staged / "_redirects").write_text(
            "".join(
                f"{old} {new} 301\n"
                for old, new in sorted(all_redirects.items())
            )
        )
        headers = (
            "/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin\n"
            "  Cache-Control: no-cache, no-transform\n"
            "  X-DNS-Prefetch-Control: off\n"
        )
        if not enabled_analytics and not fixture:
            headers += "  Content-Security-Policy: script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'\n"
        if preview:
            headers += "  X-Robots-Tag: noindex, nofollow\n"
        headers += (
            "/assets/*\n  ! Cache-Control\n  Cache-Control: public, max-age=86400\n"
            "https://:version.:subdomain.workers.dev/*\n  X-Robots-Tag: noindex, nofollow\n"
        )
        (staged / "_headers").write_text(headers)
        if indexnow:
            (staged / f"{indexnow.key}.txt").write_text(indexnow.key)
        staged.rename(output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--published", type=Path)
    parser.add_argument(
        "--analytics-config",
        type=Path,
        help="Explicit opt-in marketing build with reviewed public provider identifiers",
    )
    parser.add_argument(
        "--profile", choices=("fixture", "marketing", "staging"), default="fixture"
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="Write audit JSON outside the public output directory",
    )
    parser.add_argument("--indexnow-config", type=Path)
    parser.add_argument("--approve-indexnow-verification", action="store_true")
    parser.add_argument(
        "--indexnow-inventory",
        type=Path,
        help="Write marketing publication inventory outside output",
    )
    args = parser.parse_args()
    if args.indexnow_inventory:
        if args.profile != "marketing":
            parser.error("IndexNow inventories require the marketing profile")
        if args.indexnow_inventory.resolve().is_relative_to(args.output.resolve()):
            parser.error("Store the IndexNow inventory outside publishable output")
        if args.report and args.indexnow_inventory.resolve() == args.report.resolve():
            parser.error("Use distinct SEO and IndexNow report paths")
    if args.report and args.report.resolve().is_relative_to(args.output.resolve()):
        parser.error("Store audit reports outside publishable output")
    report = build(
        args.output,
        args.published,
        profile=args.profile,
        analytics_config=args.analytics_config,
        indexnow_config=args.indexnow_config,
        approve_indexnow_verification=args.approve_indexnow_verification,
    )
    if args.report:
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    if args.indexnow_inventory:
        snapshot = inventory(report, args.output, route_file)
        args.indexnow_inventory.write_text(json.dumps(snapshot, indent=2) + "\n")
