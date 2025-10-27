from __future__ import annotations

import gzip
import logging
import re
from html import unescape
from io import BytesIO
from typing import Any, Dict, Iterable, List, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, quote_plus, urljoin, urlparse, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import random
import time


logger = logging.getLogger(__name__)

_USER_AGENT = "StudentPracticePortal/1.0 (+https://example.com)"
_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_REF_RE = re.compile(r"\[[0-9]+\]")



def _strip_html(fragment: str) -> str:
    if not fragment:
        return ""
    cleaned = _SCRIPT_STYLE_RE.sub(" ", fragment)
    cleaned = _COMMENT_RE.sub(" ", cleaned)
    cleaned = _TAG_RE.sub(" ", cleaned)
    cleaned = _REF_RE.sub(" ", cleaned)
    cleaned = unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def _is_wikisource_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    return parsed.netloc.lower().endswith("wikisource.org")


def is_wikisource_article_url(url: str) -> bool:
    if not _is_wikisource_url(url):
        return False
    parsed = urlparse(url)
    if not parsed.path.startswith("/wiki/"):
        return False
    slug = parsed.path.split("/wiki/", 1)[-1]
    if not slug:
        return False
    head = slug.split("/", 1)[0]
    if ":" in head:
        return False
    return True

def is_wikisource_search_url(url: str) -> bool:
    if not _is_wikisource_url(url):
        return False
    try:
        parsed = urlparse(url)
    except Exception:
        return False

    # Expect path like /w/index.php
    path = parsed.path or ""
    if not path.startswith("/w/index.php"):
        logger.debug("Wikisource URL path does not match search pattern: %s", path)
        return False

    # Require a non-empty "search" query parameter
    query_pairs = dict(parse_qsl(parsed.query or "", keep_blank_values=True))
    search_value = query_pairs.get("search")
    logger.debug("Wikisource URL search parameter value: %r", search_value)
    return bool(search_value and str(search_value).strip())

def _encode_wikisource_url(url: str) -> str:
    if not url:
        return url
    try:
        split_result = urlsplit(url)
    except ValueError:
        return url

    path = quote(split_result.path, safe="/%")
    query_pairs = parse_qsl(
        split_result.query,
        keep_blank_values=True,
    )
    encoded_query_parts: List[str] = []
    for key, value in query_pairs:
        encoded_key = quote_plus(key, safe="")
        if value is None:
            encoded_query_parts.append(encoded_key)
        else:
            encoded_value = quote_plus(value, safe="")
            encoded_query_parts.append(f"{encoded_key}={encoded_value}")
    encoded_query = "&".join(encoded_query_parts)
    fragment = quote(split_result.fragment, safe="")

    return urlunsplit(
        (
            split_result.scheme,
            split_result.netloc,
            path,
            encoded_query,
            fragment,
        )
    )


def normalize_reading_materials(raw: Any) -> List[Dict[str, str]]:
    if raw is None:
        return []

    entries: Sequence[Any]
    if isinstance(raw, (list, tuple)):
        entries = list(raw)
    else:
        entries = [raw]

    normalized: List[Dict[str, str]] = []
    seen: set[str] = set()

    for entry in entries:
        search_uri = ""
        label = ""
        language = ""

        if isinstance(entry, str):
            search_uri = entry.strip()
            label = search_uri
        elif isinstance(entry, Mapping):
            search_uri = str(
                entry.get("search_uri")
                or entry.get("uri")
                or entry.get("url")
                or ""
            ).strip()
            label = str(entry.get("label") or entry.get("title") or "").strip()
            language = str(entry.get("language") or "").strip()
        else:
            continue

        if not search_uri or not _is_wikisource_url(search_uri):
            continue

        key = search_uri.lower()
        if key in seen:
            continue
        seen.add(key)

        encoded_uri = _encode_wikisource_url(search_uri)
        item: Dict[str, str] = {
            "uri": encoded_uri,
            "label": label or search_uri,
            "display_uri": search_uri,
        }
        if language:
            item["language"] = language
        normalized.append(item)

        if len(normalized) >= 4:
            break

    return normalized


def fetch_wikisource_page(url: str, *, timeout: float = 10.0) -> str | None:
    if not _is_wikisource_url(url):
        return None

    encoded_url = _encode_wikisource_url(url)
    request = Request(encoded_url, headers={"User-Agent": _USER_AGENT})
    try:
        with urlopen(request, timeout=timeout) as response:
            content = response.read()
            encoding_header = (response.headers.get("Content-Encoding") or "").lower()
            if "gzip" in encoding_header:
                try:
                    content = gzip.decompress(content)
                except (OSError, EOFError):
                    try:
                        content = gzip.GzipFile(fileobj=BytesIO(content)).read()
                    except OSError:
                        pass
            charset = response.headers.get_content_charset() or "utf-8"
            return content.decode(charset, errors="replace")
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        logger.warning("Unable to fetch %s: %s", encoded_url, exc)
        return None

def extract_article_links(html: str, base_url: str) -> List[str]:
    if not html:
        return []

    href_pattern = re.compile(r'<a\s+[^>]*href=["\'](/wiki/[^"#\']+)["\']', re.IGNORECASE)
    found: List[str] = []
    seen: set[str] = set()
    for match in href_pattern.finditer(html):
        href = match.group(1)
        absolute_url = urljoin(base_url, href)
        if not is_wikisource_article_url(absolute_url):
            continue
        if absolute_url in seen:
            continue
        seen.add(absolute_url)
        found.append(absolute_url)
    return found


def _extract_title_from_html(html: str) -> str:
    if not html:
        return ""
    match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if not match:
        return ""
    return _strip_html(match.group(1))


def _sanitize_wikisource_text(html: str, *, max_chars: int = 4000) -> str:
    if not html:
        return ""

    segment = html
    content_match = re.search(
        r'<div[^>]+id="mw-content-text"[^>]*>(.*?)<div[^>]+class="mw-navigation"',
        html,
        re.IGNORECASE | re.DOTALL,
    )
    if not content_match:
        content_match = re.search(
            r'<div[^>]+id="mw-content-text"[^>]*>(.*?)<div[^>]+class="printfooter"',
            html,
            re.IGNORECASE | re.DOTALL,
        )
    if content_match:
        segment = content_match.group(1)

    segment = _SCRIPT_STYLE_RE.sub(" ", segment)
    segment = _COMMENT_RE.sub(" ", segment)
    segment = re.sub(r"<sup[^>]*>.*?</sup>", " ", segment, flags=re.IGNORECASE | re.DOTALL)
    segment = re.sub(r"<table[^>]*>.*?</table>", " ", segment, flags=re.IGNORECASE | re.DOTALL)
    segment = re.sub(r"<figure[^>]*>.*?</figure>", " ", segment, flags=re.IGNORECASE | re.DOTALL)
    segment = re.sub(r"<span[^>]*class=\"mw-editsection\"[^>]*>.*?</span>", " ", segment, flags=re.IGNORECASE | re.DOTALL)

    text = _strip_html(segment)
    if not text:
        text = _strip_html(html)
    if not text:
        return ""

    text = text.strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip()
    return text

def _crawl_wikisource_search(
    entry: Mapping[str, Any],
    *,
    max_links: int = 5,
    timeout: float = 10.0,
) -> Dict[str, Any]:
    # polite throttle: sleep a small random amount before fetching to avoid hammering the server
    try:
        delay = random.uniform(0.5, 2.0)
        logger.debug("Throttling before fetch: sleeping %.2f seconds", delay)
        time.sleep(delay)
    except Exception:
        logger.debug("Delay interrupted or unavailable; continuing without sleep")
    direct_article_url = entry.get("uri")
    label = entry.get("label")
    language = entry.get("language")

    article_url = str(direct_article_url).strip()
    if not article_url or not (is_wikisource_article_url(article_url) or is_wikisource_search_url(article_url)):
        logger.error("Invalid Wikisource article URL: %s", article_url)
        raise ValueError(f"Invalid Wikisource article URL: {article_url!r}")

    article_html = fetch_wikisource_page(article_url, timeout=timeout)
    if not article_html:
        raise RuntimeError(f"Unable to fetch Wikisource article: {article_url}")
    title = _extract_title_from_html(article_html) or entry.get("title") or article_url.rsplit("/", 1)[-1]

    nested_links = extract_article_links(article_html, article_url)
    nested_targets = [link for link in nested_links if link != article_url]
    if len(nested_targets) >= max_links:
        next_url = random.choice(nested_targets)
        next_label = label or entry.get("title") or next_url.rsplit("/", 1)[-1]
        dive_in = _crawl_wikisource_search(
            {
                "uri": next_url,
                "title": entry.get("title"),
                "label": next_label,
                "language": language,
            },
            max_links=5,
            timeout=timeout,
        ) 
        dive_in["root_title"] = title
        return dive_in

    sanitized_text = _sanitize_wikisource_text(article_html)
    if not sanitized_text:
        raise RuntimeError(f"Empty content returned for Wikisource article: {article_url}")
    bundle: Dict[str, Any] = {
        "search_uri": None,
        "uri": article_url,
        "label": label or title,
        "results": [
            {
                "title": title,
                "content_url": article_url,
                "sanitized_text": sanitized_text,
            }
        ],
    }
    if language:
        bundle["language"] = language
    return bundle


def gather_wikisource_materials(
    reading_materials: Sequence[Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    bundles: List[Dict[str, Any]] = []
    for entry in reading_materials:
        logger.info("Gathering Wikisource materials for search: %s", entry.get("search_uri"))
        bundle = _crawl_wikisource_search(entry, max_links=1)
        bundles.append(bundle)
    return bundles
