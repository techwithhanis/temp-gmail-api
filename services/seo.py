"""On-page SEO auditing: fetch a URL and report what a search engine sees.

No Moz or Ahrefs key needed — this reads the page itself, so it costs nothing
and works on staging sites that external crawlers cannot reach.
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

USER_AGENT = "temp-gmail-api-seo-audit/1.0"
MAX_BYTES = 2_000_000


class _PageParser(HTMLParser):
    """Collects the handful of tags that on-page SEO actually depends on."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.meta: Dict[str, str] = {}
        self.og: Dict[str, str] = {}
        self.twitter: Dict[str, str] = {}
        self.canonical = ""
        self.headings: Dict[str, List[str]] = {f"h{n}": [] for n in range(1, 7)}
        self.images: List[Dict[str, str]] = []
        self.links: List[str] = []
        self.text_parts: List[str] = []
        self.lang = ""
        self.has_viewport = False
        self.structured_data = 0
        self._capture: Optional[str] = None
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        values = {k.lower(): (v or "") for k, v in attrs}
        if tag == "html":
            self.lang = values.get("lang", "")
        elif tag == "title":
            self._capture = "title"
        elif tag in self.headings:
            self._capture = tag
            self.headings[tag].append("")
        elif tag in ("script", "style"):
            if values.get("type", "").lower() == "application/ld+json":
                self.structured_data += 1
            self._skip += 1
        elif tag == "meta":
            name = (values.get("name") or values.get("property") or "").lower()
            content = values.get("content", "")
            if name == "viewport":
                self.has_viewport = True
            if name.startswith("og:"):
                self.og[name] = content
            elif name.startswith("twitter:"):
                self.twitter[name] = content
            elif name:
                self.meta[name] = content
        elif tag == "link" and "canonical" in values.get("rel", "").lower():
            self.canonical = values.get("href", "")
        elif tag == "img":
            self.images.append({"src": values.get("src", ""), "alt": values.get("alt", "")})
        elif tag == "a" and values.get("href"):
            self.links.append(values["href"])

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        if self._capture == tag or (tag == "title" and self._capture == "title"):
            self._capture = None

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._capture == "title":
            self.title += data
        elif self._capture in self.headings and self.headings[self._capture]:
            self.headings[self._capture][-1] += data
        self.text_parts.append(data)


def fetch(url: str, timeout: int = 15) -> Dict[str, Any]:
    """Fetch a URL and return status, timing, size and body."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read(MAX_BYTES)
        charset = response.headers.get_content_charset() or "utf-8"
        return {
            "url": response.geturl(),
            "status": response.status,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "bytes": len(body),
            "headers": dict(response.headers),
            "html": body.decode(charset, errors="replace"),
        }


def audit(url: str, timeout: int = 15) -> Dict[str, Any]:
    """Full on-page SEO report for one URL."""
    try:
        page = fetch(url, timeout=timeout)
    except urllib.error.HTTPError as exc:
        return {"url": url, "error": f"HTTP {exc.code}", "status": exc.code}
    except Exception as exc:
        return {"url": url, "error": f"{exc.__class__.__name__}: {exc}"}

    parser = _PageParser()
    parser.feed(page["html"])

    final_url = page["url"]
    host = urllib.parse.urlparse(final_url).netloc.lower()
    internal, external = 0, 0
    for href in parser.links:
        if href.startswith("#") or href.startswith("mailto:") or href.startswith("tel:"):
            continue
        netloc = urllib.parse.urlparse(urllib.parse.urljoin(final_url, href)).netloc.lower()
        if not netloc or netloc == host:
            internal += 1
        else:
            external += 1

    words = re.findall(r"[A-Za-z0-9']+", " ".join(parser.text_parts))
    title = parser.title.strip()
    description = parser.meta.get("description", "").strip()
    h1s = [h.strip() for h in parser.headings["h1"] if h.strip()]
    images_without_alt = [i["src"] for i in parser.images if not i["alt"].strip()]
    robots_meta = parser.meta.get("robots", "")

    checks: List[Dict[str, Any]] = []

    def check(name: str, passed: bool, detail: str, weight: int = 1) -> None:
        checks.append({"check": name, "pass": bool(passed), "detail": detail, "weight": weight})

    check("https", final_url.startswith("https://"), final_url.split("://")[0], 2)
    check("title_present", bool(title), title or "missing", 3)
    check("title_length", 15 <= len(title) <= 65, f"{len(title)} chars (ideal 15-65)", 2)
    check("meta_description", bool(description), description[:80] or "missing", 3)
    check("description_length", 50 <= len(description) <= 165,
          f"{len(description)} chars (ideal 50-165)", 2)
    check("single_h1", len(h1s) == 1, f"{len(h1s)} H1 tags", 3)
    check("canonical", bool(parser.canonical), parser.canonical or "missing", 2)
    check("viewport", parser.has_viewport, "mobile viewport set" if parser.has_viewport
          else "missing — hurts mobile ranking", 2)
    check("lang", bool(parser.lang), parser.lang or "missing", 1)
    check("open_graph", bool(parser.og.get("og:title")),
          parser.og.get("og:title", "missing"), 1)
    check("structured_data", parser.structured_data > 0,
          f"{parser.structured_data} JSON-LD block(s)", 2)
    check("image_alt", not images_without_alt,
          f"{len(images_without_alt)} image(s) without alt", 2)
    check("word_count", len(words) >= 300, f"{len(words)} words", 2)
    check("indexable", "noindex" not in robots_meta.lower(),
          robots_meta or "no robots meta (indexable)", 3)
    check("response_time", page["elapsed_ms"] < 1500, f"{page['elapsed_ms']} ms", 2)
    check("page_size", page["bytes"] < 1_000_000, f"{page['bytes'] // 1024} KB", 1)
    check("internal_links", internal >= 3, f"{internal} internal links", 1)

    earned = sum(c["weight"] for c in checks if c["pass"])
    total = sum(c["weight"] for c in checks)
    score = round(earned / total * 100) if total else 0

    return {
        "url": final_url,
        "status": page["status"],
        "score": score,
        "grade": "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D",
        "elapsed_ms": page["elapsed_ms"],
        "bytes": page["bytes"],
        "title": title,
        "description": description,
        "canonical": parser.canonical,
        "lang": parser.lang,
        "headings": {k: v for k, v in parser.headings.items() if v},
        "word_count": len(words),
        "images": len(parser.images),
        "images_without_alt": len(images_without_alt),
        "links": {"internal": internal, "external": external},
        "open_graph": parser.og,
        "twitter": parser.twitter,
        "structured_data_blocks": parser.structured_data,
        "checks": checks,
        "failed": [c["check"] for c in checks if not c["pass"]],
    }


def robots_and_sitemap(url: str, timeout: int = 10) -> Dict[str, Any]:
    """Read robots.txt and list the sitemaps it points to."""
    parsed = urllib.parse.urlparse(url if "://" in url else "https://" + url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    result: Dict[str, Any] = {"site": root, "robots_txt": None, "sitemaps": [],
                              "disallow": [], "error": None}
    try:
        page = fetch(f"{root}/robots.txt", timeout=timeout)
        body = page["html"]
        result["robots_txt"] = page["status"]
        for line in body.splitlines():
            line = line.strip()
            if line.lower().startswith("sitemap:"):
                result["sitemaps"].append(line.split(":", 1)[1].strip())
            elif line.lower().startswith("disallow:"):
                value = line.split(":", 1)[1].strip()
                if value:
                    result["disallow"].append(value)
    except Exception as exc:
        result["error"] = f"{exc.__class__.__name__}: {exc}"

    if not result["sitemaps"]:
        try:
            probe = fetch(f"{root}/sitemap.xml", timeout=timeout)
            if probe["status"] == 200:
                result["sitemaps"].append(f"{root}/sitemap.xml")
        except Exception:
            pass
    return result
