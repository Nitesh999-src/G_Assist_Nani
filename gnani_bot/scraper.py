"""Phase 1: depth-0 scraper for gnani.ai.

Fetches each target page exactly once (no link following), extracts the
visible content while preserving the heading hierarchy, and persists:

* ``data/gnani_knowledge.md``   -- curated, LLM-ready markdown.
* ``data/scrape_manifest.json`` -- provenance (URL, title, checksum, time).
* ``data/raw/<slug>.html``      -- pristine HTML snapshots for auditability.

Designed to be run once and trusted: transient network failures are retried
with exponential backoff, every response is validated, and all file writes
go through atomic replace so a crash can never leave a half-written
knowledge base.
"""

import hashlib
import json
import logging
import random
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx
from bs4 import BeautifulSoup, Tag

from .config import DATA_DIR, KNOWLEDGE_PATH, MANIFEST_PATH, RAW_DIR

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
REQUEST_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
MAX_ATTEMPTS = 4
BACKOFF_BASE_SECONDS = 1.5
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})

# Tags whose content is never user-visible prose.
_STRIP_TAGS = ("script", "style", "noscript", "template", "iframe", "svg", "form")
# Block-level tags emitted as markdown, in document order.
_HEADING_PREFIX = {f"h{n}": "#" * n + " " for n in range(1, 7)}
_TEXT_TAGS = ("p", "li", "blockquote", "figcaption")
_BLOCK_TAGS = tuple(_HEADING_PREFIX) + _TEXT_TAGS
# Form/UI artifacts that carry no knowledge about the company.
_NOISE_LINES = frozenset(
    line.casefold()
    for line in (
        "thank you! your submission has been received!",
        "oops! something went wrong while submitting the form.",
        "book a demo",
        "start building",
        "record now",
        "stop",
        "starting",
    )
)


class ScrapeError(RuntimeError):
    """Raised when a page cannot be fetched or yields no usable content."""


@dataclass(frozen=True, slots=True)
class ScrapeTarget:
    """A single page to capture at depth 0."""

    url: str
    slug: str
    section_title: str


@dataclass(frozen=True, slots=True)
class ScrapedPage:
    """The extracted result for one target."""

    target: ScrapeTarget
    title: str
    description: str
    markdown: str
    html_sha256: str
    fetched_at: str


TARGETS: tuple[ScrapeTarget, ...] = (
    ScrapeTarget("https://www.gnani.ai/", "home", "Gnani.ai — Home"),
    ScrapeTarget("https://www.gnani.ai/about-us", "about-us", "Gnani.ai — About Us"),
)


def _fetch(client: httpx.Client, url: str) -> str:
    """Fetch ``url`` with bounded retries and exponential backoff."""
    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = client.get(url)
            if response.status_code in RETRYABLE_STATUS:
                raise httpx.HTTPStatusError(
                    f"retryable status {response.status_code}",
                    request=response.request,
                    response=response,
                )
            response.raise_for_status()
            if not response.text.strip():
                raise ScrapeError(f"Empty response body from {url}")
            return response.text
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status is not None and status not in RETRYABLE_STATUS:
                raise ScrapeError(f"{url} returned HTTP {status}") from exc
            last_error = exc
            if attempt < MAX_ATTEMPTS:
                delay = BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))
                delay += random.uniform(0.0, 0.5)
                logger.warning(
                    "Attempt %d/%d for %s failed (%s); retrying in %.1fs",
                    attempt, MAX_ATTEMPTS, url, exc, delay,
                )
                time.sleep(delay)
    raise ScrapeError(f"Failed to fetch {url} after {MAX_ATTEMPTS} attempts") from last_error


def _clean_text(value: str) -> str:
    """Collapse runs of whitespace produced by nested inline markup."""
    return re.sub(r"\s+", " ", value).strip()


def _is_leaf_text_div(element: Tag) -> bool:
    """True for a div that carries its own text with no block children.

    Webflow-style sites put stats and card copy directly in divs; this
    recovers that text without duplicating content owned by real blocks.
    """
    if element.name != "div":
        return False
    if element.find(list(_BLOCK_TAGS) + ["div"]) is not None:
        return False
    return bool(element.get_text(strip=True))


def _extract_markdown(soup: BeautifulSoup) -> str:
    """Convert the page body to deduplicated, heading-structured markdown."""
    body = soup.body
    if body is None:
        raise ScrapeError("Document has no <body> element")

    for tag in body.find_all(_STRIP_TAGS):
        tag.decompose()

    lines: list[str] = []
    seen: set[str] = set()
    for element in body.find_all(list(_BLOCK_TAGS) + ["div"]):
        if element.name == "div" and not _is_leaf_text_div(element):
            continue
        # Skip blocks nested inside another captured block (e.g. p in li).
        parent_block = element.find_parent(list(_BLOCK_TAGS))
        if parent_block is not None and element.name not in _HEADING_PREFIX:
            continue

        text = _clean_text(element.get_text(" ", strip=True))
        if len(text) < 2:
            continue
        fingerprint = text.casefold()
        if fingerprint in seen or fingerprint in _NOISE_LINES:
            continue
        seen.add(fingerprint)

        if element.name in _HEADING_PREFIX:
            lines.append(f"\n{_HEADING_PREFIX[element.name]}{text}\n")
        elif element.name == "li":
            lines.append(f"- {text}")
        else:
            lines.append(text)

    markdown = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(markdown) < 200:
        raise ScrapeError("Extracted content is implausibly small; layout may have changed")
    return markdown


def _parse(target: ScrapeTarget, html: str) -> ScrapedPage:
    """Parse fetched HTML into a :class:`ScrapedPage`."""
    soup = BeautifulSoup(html, "html.parser")

    title = _clean_text(soup.title.get_text()) if soup.title else target.section_title
    description = ""
    meta = soup.find("meta", attrs={"name": "description"})
    if isinstance(meta, Tag):
        description = _clean_text(str(meta.get("content") or ""))

    return ScrapedPage(
        target=target,
        title=title,
        description=description,
        markdown=_extract_markdown(soup),
        html_sha256=hashlib.sha256(html.encode("utf-8")).hexdigest(),
        fetched_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def _atomic_write(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` via a temp file + atomic replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def _render_knowledge_base(pages: list[ScrapedPage]) -> str:
    """Assemble per-page markdown into one LLM-ready document."""
    parts = [
        "# Gnani.ai Knowledge Base",
        "",
        "Source: official gnani.ai website (depth-0 capture of the pages "
        "listed below). This document is the sole ground truth for the "
        "Gnani assistant.",
        "",
    ]
    for page in pages:
        parts += [
            "---",
            "",
            f"# SOURCE PAGE: {page.target.section_title}",
            f"- URL: {page.target.url}",
            f"- Page title: {page.title}",
        ]
        if page.description:
            parts.append(f"- Meta description: {page.description}")
        parts += [f"- Captured: {page.fetched_at}", "", page.markdown, ""]
    return "\n".join(parts)


def scrape_all(targets: tuple[ScrapeTarget, ...] = TARGETS) -> Path:
    """Run the full Phase 1 pipeline and return the knowledge-base path.

    All targets are fetched and parsed before anything is written, so the
    on-disk knowledge base is only ever replaced by a complete new capture.
    """
    pages: list[ScrapedPage] = []
    raw_html: dict[str, str] = {}

    with httpx.Client(
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
        timeout=REQUEST_TIMEOUT,
        follow_redirects=True,
        http2=False,
    ) as client:
        for target in targets:
            logger.info("Fetching %s", target.url)
            html = _fetch(client, target.url)
            raw_html[target.slug] = html
            pages.append(_parse(target, html))
            logger.info(
                "Extracted %d chars from %s", len(pages[-1].markdown), target.url
            )

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for slug, html in raw_html.items():
        _atomic_write(RAW_DIR / f"{slug}.html", html)

    _atomic_write(KNOWLEDGE_PATH, _render_knowledge_base(pages))

    manifest = {
        "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "pages": [
            {
                "url": p.target.url,
                "slug": p.target.slug,
                "title": p.title,
                "description": p.description,
                "html_sha256": p.html_sha256,
                "markdown_chars": len(p.markdown),
                "fetched_at": p.fetched_at,
            }
            for p in pages
        ],
    }
    _atomic_write(MANIFEST_PATH, json.dumps(manifest, indent=2) + "\n")

    logger.info("Knowledge base written to %s", KNOWLEDGE_PATH)
    return KNOWLEDGE_PATH
