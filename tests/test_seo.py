"""Tests for the on-page SEO auditor (no network: fetch is stubbed)."""

from __future__ import annotations

from services import seo

GOOD_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <title>Self-hosted uptime monitor with Discord alerts</title>
  <meta name="description" content="An open source uptime monitor you can host yourself, with Discord and Telegram alerts, latency tracking and a public status page." />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta property="og:title" content="Uptime Pulse Monitor" />
  <link rel="canonical" href="https://example.com/" />
  <script type="application/ld+json">{"@type":"SoftwareApplication"}</script>
</head>
<body>
  <h1>Uptime monitoring you host yourself</h1>
  <h2>Features</h2>
  <img src="/a.png" alt="dashboard" />
  <a href="/docs">Docs</a><a href="/pricing">Pricing</a><a href="/about">About</a>
  <a href="https://github.com/x">GitHub</a>
  <p>%s</p>
</body></html>""" % ("word " * 400)

BAD_PAGE = """<html><head>
  <meta name="robots" content="noindex" />
</head><body>
  <h1>One</h1><h1>Two</h1>
  <img src="/a.png" />
  <p>short</p>
</body></html>"""


def _stub(monkeypatch, html, status=200, elapsed=120, size=None):
    monkeypatch.setattr(seo, "fetch", lambda url, timeout=15: {
        "url": "https://example.com/", "status": status, "elapsed_ms": elapsed,
        "bytes": size if size is not None else len(html), "headers": {}, "html": html,
    })


def test_good_page_scores_high(monkeypatch):
    _stub(monkeypatch, GOOD_PAGE)
    report = seo.audit("example.com")
    assert report["score"] >= 90
    assert report["grade"] == "A"
    assert report["failed"] == []


def test_extracts_title_description_and_canonical(monkeypatch):
    _stub(monkeypatch, GOOD_PAGE)
    report = seo.audit("example.com")
    assert report["title"].startswith("Self-hosted uptime monitor")
    assert "open source uptime monitor" in report["description"]
    assert report["canonical"] == "https://example.com/"
    assert report["lang"] == "en"


def test_counts_links_and_images(monkeypatch):
    _stub(monkeypatch, GOOD_PAGE)
    report = seo.audit("example.com")
    assert report["links"]["internal"] == 3
    assert report["links"]["external"] == 1
    assert report["images"] == 1 and report["images_without_alt"] == 0


def test_detects_structured_data(monkeypatch):
    _stub(monkeypatch, GOOD_PAGE)
    assert seo.audit("example.com")["structured_data_blocks"] == 1


def test_bad_page_reports_each_problem(monkeypatch):
    _stub(monkeypatch, BAD_PAGE, elapsed=2500)
    report = seo.audit("example.com")
    failed = set(report["failed"])
    assert {"title_present", "meta_description", "single_h1", "canonical",
            "viewport", "image_alt", "word_count", "indexable",
            "response_time"} <= failed
    assert report["score"] < 50


def test_noindex_is_flagged(monkeypatch):
    _stub(monkeypatch, BAD_PAGE)
    report = seo.audit("example.com")
    assert "indexable" in report["failed"]


def test_fetch_failure_is_reported(monkeypatch):
    def boom(url, timeout=15):
        raise OSError("dns failure")
    monkeypatch.setattr(seo, "fetch", boom)
    report = seo.audit("example.com")
    assert "error" in report


def test_robots_parsing(monkeypatch):
    robots = "User-agent: *\nDisallow: /admin\nSitemap: https://example.com/sitemap.xml\n"
    monkeypatch.setattr(seo, "fetch", lambda url, timeout=10: {
        "url": url, "status": 200, "elapsed_ms": 10, "bytes": len(robots),
        "headers": {}, "html": robots,
    })
    result = seo.robots_and_sitemap("https://example.com/page")
    assert result["sitemaps"] == ["https://example.com/sitemap.xml"]
    assert result["disallow"] == ["/admin"]
    assert result["site"] == "https://example.com"
