"""Offline production inventory, change planning and mock-only IndexNow rehearsal."""

import argparse
import json
import os
import re
import secrets
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

HOST = "octascene.com"
SITE = f"https://{HOST}"
MARKETING_ENTRY_ROUTES = frozenset(
    {
        "/",
        "/features",
        "/showcase",
        "/roadmap",
        "/blog/",
        "/docs/",
        "/early-access",
        "/features/project-script",
        "/features/narration",
        "/features/director",
        "/features/generation-review",
        "/features/timeline-validation",
        "/features/reliability-export",
    }
)
RESERVED_CONTENT_SLUGS = {
    "account",
    "admin",
    "api",
    "auth",
    "cms",
    "downloads",
    "draft",
    "drafts",
    "fixture",
    "installers",
    "preview",
    "private",
    "search",
    "staging",
    "unsubscribe",
}
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
KEY = re.compile(r"[a-f0-9]{32,128}")
MAX_BATCH = 100
MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class Configuration:
    key: str
    production_enabled: bool

    def __post_init__(self):
        if (
            not isinstance(self.key, str)
            or not KEY.fullmatch(self.key)
            or type(self.production_enabled) is not bool
        ):
            raise ValueError("Invalid IndexNow configuration")

    @property
    def key_location(self):
        return f"{SITE}/{self.key}.txt"


def create_configuration(path):
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w") as target:
        json.dump(
            {"host": HOST, "key": secrets.token_hex(24), "production_enabled": False},
            target,
            indent=2,
        )
        target.write("\n")


def read_configuration(path):
    if path.stat().st_size > 1024:
        raise ValueError("IndexNow configuration is too large")
    data = json.loads(path.read_text())
    if (
        not isinstance(data, dict)
        or data.keys() != {"host", "key", "production_enabled"}
        or data["host"] != HOST
    ):
        raise ValueError("Invalid IndexNow configuration")
    return Configuration(data["key"], data["production_enabled"])


def verification_configuration(path, profile, approved):
    if path is None and not approved:
        return None
    if profile != "marketing" or not approved or path is None:
        raise ValueError(
            "IndexNow verification requires an explicitly approved marketing build"
        )
    config = read_configuration(path)
    if not config.production_enabled:
        raise ValueError("IndexNow production is disabled")
    return config


def content_kind(route):
    if route in MARKETING_ENTRY_ROUTES:
        return "page"
    match = (
        re.fullmatch(rf"/(docs|blog)/({SLUG})/", route) if len(route) <= 88 else None
    )
    if match and match[2] not in RESERVED_CONTENT_SLUGS:
        return "guide" if match[1] == "docs" else "article"
    return None


def inventory(report, site, route_file):
    """Capture main content plus page metadata from the generated indexable public set."""
    pages = []
    for entry in report:
        route = entry["route"]
        kind = content_kind(route)
        if (
            not kind
            or entry["indexed"] is not True
            or entry["canonical"] != SITE + route
        ):
            continue
        if kind == "article" and "BlogPosting" not in entry["structured_data"]:
            continue
        html = (site / route_file(route)).read_text()
        main = re.search(r"<main\b[^>]*>(.*?)</main>", html, re.DOTALL | re.IGNORECASE)
        if not main:
            raise ValueError("IndexNow inventory requires page main content")
        metadata = re.findall(
            r"<title(?:\s[^>]*)?>.*?</title>|<meta (?:name=\"description\"|property=\"og:[^\"]+\")[^>]*>",
            html,
            re.DOTALL,
        )
        filenames = set(re.findall(
            r"\bassets/([a-z0-9][a-z0-9.-]*\.(?:avif|jpe?g|png|svg|webp))\b",
            "\n".join([main[1], *metadata]),
        ))
        if route == "/":
            # The homepage hero backgrounds are referenced from CSS.
            filenames.update(("hero-left.jpg", "hero-right.jpg"))
        media = {}
        for filename in filenames:
            asset = site / "assets" / filename
            if asset.is_file():
                media[filename] = sha256(asset.read_bytes()).hexdigest()
        fingerprint = json.dumps(
            [route, metadata, main[1], media], ensure_ascii=False, sort_keys=True
        ).encode()
        pages.append(
            {
                "url": entry["canonical"],
                "kind": kind,
                "sha256": sha256(fingerprint).hexdigest(),
            }
        )
    return {"version": 1, "host": HOST, "profile": "marketing", "pages": pages}


def _pages(snapshot):
    if (
        not isinstance(snapshot, dict)
        or snapshot.keys() != {"version", "host", "profile", "pages"}
        or type(snapshot["version"]) is not int
        or snapshot["version"] != 1
        or snapshot["host"] != HOST
        or snapshot["profile"] != "marketing"
        or not isinstance(snapshot["pages"], list)
        or len(snapshot["pages"]) > 2000
    ):
        raise ValueError("IndexNow requires a marketing publication inventory")
    pages = {}
    for entry in snapshot["pages"]:
        if not isinstance(entry, dict) or entry.keys() != {"url", "kind", "sha256"}:
            raise ValueError("Invalid IndexNow inventory entry")
        url = entry["url"]
        if not isinstance(url, str) or not url.startswith(SITE + "/"):
            raise ValueError("Noncanonical IndexNow URL")
        kind = content_kind(url[len(SITE) :])
        fingerprint = entry["sha256"]
        if (
            kind is None
            or kind != entry["kind"]
            or not isinstance(fingerprint, str)
            or not re.fullmatch(r"[a-f0-9]{64}", fingerprint)
        ):
            raise ValueError("Invalid IndexNow content entry")
        if url in pages and pages[url] != fingerprint:
            raise ValueError("Conflicting IndexNow inventory entries")
        pages[url] = fingerprint
    if SITE + "/" not in pages:
        raise ValueError("IndexNow inventory is missing the canonical homepage")
    return pages


def read_inventory(path):
    if path.stat().st_size > 1_000_000:
        raise ValueError("IndexNow inventory is too large")
    return json.loads(path.read_text())


@dataclass(frozen=True)
class Batch:
    identifier: str
    urls: tuple[str, ...]


def plan_changes(previous, current, *, batch_size=MAX_BATCH):
    if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH:
        raise ValueError("Invalid IndexNow batch size")
    old, new = _pages(previous), _pages(current)
    changes = []
    for url in sorted(old.keys() | new.keys()):
        before, after = old.get(url), new.get(url)
        if before != after:
            operation = (
                "removed" if after is None else "added" if before is None else "updated"
            )
            changes.append(
                {"operation": operation, "url": url, "before": before, "after": after}
            )
    batches = []
    for start in range(0, len(changes), batch_size):
        group = changes[start : start + batch_size]
        identifier = sha256(json.dumps(group, sort_keys=True).encode()).hexdigest()
        batches.append(Batch(identifier, tuple(change["url"] for change in group)))
    return changes, batches


@dataclass(frozen=True)
class Reply:
    status: int
    retry_after: int | None = None


@dataclass(frozen=True)
class BatchResult:
    identifier: str
    state: str
    attempts: int
    retry_after: int | None = None


def rehearse(config, batches, *, mock_transport, acknowledged=()):
    """Exercise request/response policy with an injected mock. No HTTP transport is provided."""
    if not config.production_enabled:
        raise ValueError("IndexNow production is disabled")
    seen = set(acknowledged)
    urls_seen = set()
    results = []
    for batch in batches:
        if batch.identifier in seen:
            continue
        if (
            not 1 <= len(batch.urls) <= MAX_BATCH
            or len(set(batch.urls)) != len(batch.urls)
            or any(
                not url.startswith(SITE + "/")
                or not content_kind(url[len(SITE) :])
                or url in urls_seen
                for url in batch.urls
            )
        ):
            raise ValueError("Unsafe or duplicate URLs in IndexNow batch")
        seen.add(batch.identifier)
        urls_seen.update(batch.urls)
        payload = {
            "host": HOST,
            "key": config.key,
            "keyLocation": config.key_location,
            "urlList": list(batch.urls),
        }
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                reply = mock_transport(payload)
            except (TimeoutError, OSError):
                reply = Reply(503)
            if reply.status in {200, 202}:
                state = "received" if reply.status == 200 else "key_pending"
                result = BatchResult(batch.identifier, state, attempt)
                break
            retry_after = (
                reply.retry_after
                if type(reply.retry_after) is int and reply.retry_after >= 0
                else None
            )
            if reply.status == 429 or (
                500 <= reply.status <= 599 and retry_after is not None
            ):
                result = BatchResult(
                    batch.identifier,
                    "deferred",
                    attempt,
                    retry_after if retry_after is not None else 60,
                )
                break
            if not 500 <= reply.status <= 599:
                result = BatchResult(batch.identifier, "rejected", attempt)
                break
        else:
            result = BatchResult(batch.identifier, "transient_failure", MAX_ATTEMPTS)
        results.append(result)
        if result.state in {"deferred", "key_pending", "rejected", "transient_failure"}:
            break
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser(
        "new-config", help="Create a private, disabled local key configuration"
    )
    generate.add_argument("path", type=Path)
    plan = commands.add_parser(
        "plan", help="Compare two publication inventories locally"
    )
    plan.add_argument("previous", type=Path)
    plan.add_argument("current", type=Path)
    args = parser.parse_args()
    if args.command == "new-config":
        create_configuration(args.path)
    else:
        changes, batches = plan_changes(
            read_inventory(args.previous), read_inventory(args.current)
        )
        print(
            json.dumps(
                {
                    "changes": changes,
                    "batches": [
                        {"id": batch.identifier, "urls": batch.urls}
                        for batch in batches
                    ],
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
