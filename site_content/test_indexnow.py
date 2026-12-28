import json
from stat import S_IMODE

import pytest
from build_site import build, route_file
from indexnow import (
    HOST,
    SITE,
    Batch,
    Configuration,
    Reply,
    create_configuration,
    inventory,
    plan_changes,
    read_configuration,
    rehearse,
)
from test_build_site import published

KEY = "a" * 48


def page(route, digest="1", kind="page"):
    return {"url": SITE + route, "kind": kind, "sha256": digest * 64}


def snapshot(*pages):
    return {
        "version": 1,
        "host": HOST,
        "profile": "marketing",
        "pages": [page("/"), *pages],
    }


def test_locally_generated_config_is_private_inert_and_never_overwritten(tmp_path):
    configuration = tmp_path / "indexnow.json"
    create_configuration(configuration)
    settings = read_configuration(configuration)
    assert not settings.production_enabled
    assert len(settings.key) == 48
    assert S_IMODE(configuration.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        create_configuration(configuration)
    assert read_configuration(configuration) == settings


def test_verification_file_requires_both_gates_and_marketing_profile(tmp_path):
    config = tmp_path / "configured.json"
    config.write_text(
        json.dumps({"host": HOST, "key": KEY, "production_enabled": False})
    )
    output = tmp_path / "build"
    with pytest.raises(ValueError, match="disabled"):
        build(
            output,
            profile="marketing",
            indexnow_config=config,
            approve_indexnow_verification=True,
        )
    config.write_text(
        json.dumps({"host": HOST, "key": KEY, "production_enabled": True})
    )
    for profile, approved, path in [
        ("marketing", False, config),
        ("marketing", True, None),
        ("fixture", True, config),
        ("staging", True, config),
    ]:
        with pytest.raises(ValueError, match="explicitly approved marketing build"):
            build(
                output,
                profile=profile,
                indexnow_config=path,
                approve_indexnow_verification=approved,
            )
        assert not output.exists()
    build(
        output,
        profile="marketing",
        indexnow_config=config,
        approve_indexnow_verification=True,
    )
    assert (output / f"{KEY}.txt").read_text() == KEY
    assert KEY not in (output / "sitemap.xml").read_text()


def test_inventory_uses_only_indexable_generated_pages_and_published_articles(tmp_path):
    output = tmp_path / "site"
    projection = tmp_path / "published.json"
    projection.write_text(json.dumps([published("chapter-guide", "Chapter guide")]))
    report = build(output, projection, profile="marketing")
    result = inventory(report, output, route_file)
    paths = {item["url"].removeprefix(SITE) for item in result["pages"]}
    assert {"/", "/docs/getting-started/", "/blog/chapter-guide/"} <= paths
    assert not paths & {
        "/blog/search/",
        "/account",
        "/downloads",
        "/privacy",
        "/404.html",
        "/admin/",
    }
    assert not any(
        route.startswith(("/blog/category/", "/blog/tag/", "/blog/author/"))
        for route in paths
    )
    assert list(output.glob("*.txt")) == [output / "robots.txt"]
    projection.write_text(
        json.dumps([{**published("private-draft", "Private draft"), "status": "draft"}])
    )
    with pytest.raises(ValueError, match="Only published"):
        build(tmp_path / "invalid", projection, profile="marketing")


def test_diff_handles_add_update_remove_and_duplicates_with_stable_bounded_batches():
    old = snapshot(page("/blog/old-post/", kind="article"), page("/features"))
    new = snapshot(
        page("/features", "2"),
        page("/features", "2"),
        page("/blog/new-post/", kind="article"),
    )
    changes, batches = plan_changes(old, new, batch_size=2)
    assert [(item["operation"], item["url"]) for item in changes] == [
        ("added", SITE + "/blog/new-post/"),
        ("removed", SITE + "/blog/old-post/"),
        ("updated", SITE + "/features"),
    ]
    assert [len(batch.urls) for batch in batches] == [2, 1]
    assert plan_changes(old, new, batch_size=2) == (changes, batches)
    assert plan_changes(new, new) == ([], [])
    with pytest.raises(ValueError, match="Conflicting"):
        plan_changes(old, snapshot(page("/features"), page("/features", "2")))


@pytest.mark.parametrize(
    "bad",
    [
        "http://octascene.com/features",
        "https://www.octascene.com/features",
        SITE + "/features.html",
        SITE + "/features?private=1",
        SITE + "/features#topic",
        SITE + "/api/health",
        SITE + "/account",
        SITE + "/auth/start",
        SITE + "/admin/",
        SITE + "/blog/search/",
        SITE + "/blog/preview/",
        SITE + "/downloads/",
        SITE + "/blog/category/workflow/",
        "https://dev.octascene.com/features",
    ],
)
def test_rejects_noncanonical_and_protected_urls(bad):
    invalid = snapshot({"url": bad, "kind": "article", "sha256": "1" * 64})
    with pytest.raises(ValueError, match="IndexNow"):
        plan_changes(snapshot(), invalid)


def test_mock_only_retry_defer_and_acknowledgement():
    _, batches = plan_changes(
        snapshot(), snapshot(page("/features"), page("/roadmap")), batch_size=1
    )
    calls = []

    def mock(payload):
        calls.append(payload)
        if len(calls) == 1:
            raise TimeoutError("synthetic timeout")
        if len(calls) == 2:
            return Reply(200)
        return Reply(429, 90)

    with pytest.raises(ValueError, match="disabled"):
        rehearse(Configuration(KEY, False), batches, mock_transport=mock)
    assert calls == []
    results = rehearse(Configuration(KEY, True), batches, mock_transport=mock)
    assert [(item.state, item.attempts, item.retry_after) for item in results] == [
        ("received", 2, None),
        ("deferred", 1, 90),
    ]
    assert calls[0] == calls[1]
    assert calls[0] == {
        "host": HOST,
        "key": KEY,
        "keyLocation": SITE + f"/{KEY}.txt",
        "urlList": [SITE + "/features"],
    }
    replay = rehearse(
        Configuration(KEY, True),
        batches,
        mock_transport=lambda _: Reply(202),
        acknowledged={batches[0].identifier},
    )
    assert [(row.identifier, row.state) for row in replay] == [
        (batches[1].identifier, "key_pending")
    ]
    with pytest.raises(ValueError, match="Unsafe"):
        rehearse(
            Configuration(KEY, True),
            [Batch("invalid", (SITE + "/admin/",))],
            mock_transport=mock,
        )


@pytest.mark.parametrize(
    ("status", "expected", "attempts"),
    [
        (400, "rejected", 1),
        (403, "rejected", 1),
        (422, "rejected", 1),
        (503, "transient_failure", 2),
    ],
)
def test_mock_failure_stops_before_later_batches(status, expected, attempts):
    _, batches = plan_changes(
        snapshot(), snapshot(page("/features"), page("/roadmap")), batch_size=1
    )
    (result,) = rehearse(
        Configuration(KEY, True), batches, mock_transport=lambda _: Reply(status)
    )
    assert result.state == expected and result.attempts == attempts


def test_same_url_with_updated_image_bytes_enters_change_plan(tmp_path):
    output = tmp_path / "site"
    report = build(output, profile="marketing")
    before = inventory(report, output, route_file)
    image = output / "assets/hero-left.jpg"
    image.write_bytes(image.read_bytes() + b"fixture image revision")
    after = inventory(report, output, route_file)
    changes, _ = plan_changes(before, after)
    assert any(
        change["url"] == SITE + "/" and change["operation"] == "updated"
        for change in changes
    )
