"""Ad Rock Email Extractor - Apify Actor.

Crawls one or more websites (homepage and internal pages, up to a configurable
depth and page budget) and stores every unique public email address found,
once per run, in the default dataset and in an emails.csv record.
"""

import asyncio
import csv
import io
import re
from urllib.parse import unquote, urljoin, urlparse

import httpx
from apify import Actor
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Defaults and limits
# ---------------------------------------------------------------------------

DEFAULT_MAX_PAGES_PER_SITE = 50
DEFAULT_MAX_DEPTH = 1
DEFAULT_MAX_CONCURRENCY = 10
REQUEST_TIMEOUT = 20.0
MAX_RETRIES = 2
RETRY_STATUSES = {429, 500, 502, 503, 504}
GROUP_SIZE = 50

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8,es;q=0.7",
}

# Input keys accepted for the URL list (current schema uses "urls").
URL_INPUT_KEYS = (
    "urls",
    "startUrls",
    "start_urls",
    "url",
    "listaDeUrls",
    "lista_de_urls",
)

# Links to these file types are never fetched.
SKIPPED_LINK_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".avif", ".ico", ".bmp",
    ".pdf", ".zip", ".rar", ".7z", ".gz", ".tar",
    ".mp3", ".mp4", ".webm", ".mov", ".avi", ".wav",
    ".css", ".js", ".json", ".xml", ".txt", ".csv",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".woff", ".woff2", ".ttf", ".eot",
)

# ---------------------------------------------------------------------------
# Email extraction
# ---------------------------------------------------------------------------

EMAIL_REGEX = re.compile(
    r"(?<![\w.+%-])"
    r"[a-z0-9][a-z0-9._%+-]{0,63}"
    r"@"
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"[a-z]{2,24}"
    r"(?![\w-])",
    re.IGNORECASE,
)

# "TLDs" that are really file extensions (e.g. logo@2x.png).
FILE_EXTENSION_TLDS = {
    "png", "jpg", "jpeg", "gif", "svg", "webp", "avif", "ico", "bmp", "tif", "tiff",
    "css", "js", "json", "pdf", "mp4", "webm", "mov", "php", "html", "htm", "asp", "aspx",
}

# Placeholder and tracking domains that never belong to a real contact.
BLOCKED_EMAIL_DOMAINS = {
    "example.com", "example.org", "example.net", "domain.com", "yourdomain.com",
    "seudominio.com", "seudominio.com.br", "email.com.br",
}
BLOCKED_EMAIL_DOMAIN_SUFFIXES = (".sentry.io", "sentry.io", "wixpress.com", ".wixpress.com")


def normalize_email(raw: str) -> str | None:
    """Lowercase and validate one email candidate. Returns None if invalid."""
    email = unquote(raw).strip().strip(".,;:'\"()<>[]{}").lower()
    if email.count("@") != 1:
        return None
    local, domain = email.split("@")
    if not local or not domain or len(email) > 254:
        return None
    if local.startswith(".") or local.endswith(".") or ".." in local or ".." in domain:
        return None
    tld = domain.rsplit(".", 1)[-1]
    if tld in FILE_EXTENSION_TLDS:
        return None
    if domain in BLOCKED_EMAIL_DOMAINS or domain.endswith(BLOCKED_EMAIL_DOMAIN_SUFFIXES):
        return None
    if not EMAIL_REGEX.fullmatch(email):
        return None
    return email


def decode_cloudflare_email(encoded: str) -> str | None:
    """Decode a Cloudflare 'email protection' hex string."""
    try:
        key = int(encoded[:2], 16)
        return "".join(
            chr(int(encoded[i:i + 2], 16) ^ key) for i in range(2, len(encoded), 2)
        )
    except (ValueError, IndexError):
        return None


def extract_emails(soup: BeautifulSoup) -> list[str]:
    """Return valid emails from page text, mailto links and Cloudflare-protected emails.

    The order is stable (order of appearance) so results are reproducible.
    """
    candidates: list[str] = []

    # 1. mailto: links (the visible text may differ from the address).
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:"):
            addresses = href[7:].split("?", 1)[0]
            candidates.extend(part for part in addresses.split(",") if part)
        elif "/cdn-cgi/l/email-protection#" in href:
            decoded = decode_cloudflare_email(href.rsplit("#", 1)[-1])
            if decoded:
                candidates.append(decoded)

    # 2. Cloudflare obfuscated spans.
    for tag in soup.find_all(attrs={"data-cfemail": True}):
        decoded = decode_cloudflare_email(tag["data-cfemail"])
        if decoded:
            candidates.append(decoded)

    # 3. Visible text, without scripts and styles.
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    candidates.extend(EMAIL_REGEX.findall(soup.get_text(" ", strip=True)))

    seen: set[str] = set()
    emails: list[str] = []
    for raw in candidates:
        email = normalize_email(raw)
        if email and email not in seen:
            seen.add(email)
            emails.append(email)
    return emails


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------


def coerce_urls(value) -> list[str]:
    """Accept a list of strings, a list of {url: ...} objects or a newline-separated string."""
    if value is None:
        return []
    if isinstance(value, str):
        return [line.strip() for line in value.splitlines() if line.strip()]
    if isinstance(value, dict):
        url = value.get("url")
        return [url] if isinstance(url, str) else []
    if isinstance(value, list):
        urls = []
        for item in value:
            urls.extend(coerce_urls(item))
        return urls
    return []


def host_key(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def normalize_link(base: str, href: str | None) -> str | None:
    """Absolute http(s) URL without fragment, or None for links that are not pages."""
    if not href:
        return None
    href = href.strip()
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return None
    parsed = urlparse(urljoin(base, href))
    if parsed.scheme not in ("http", "https"):
        return None
    if parsed.path.lower().endswith(SKIPPED_LINK_EXTENSIONS):
        return None
    return parsed._replace(fragment="", path=parsed.path or "/").geturl()


def int_input(input_data: dict, key: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(input_data.get(key, default))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


# ---------------------------------------------------------------------------
# Crawling
# ---------------------------------------------------------------------------


async def fetch_html(client: httpx.AsyncClient, url: str) -> tuple[str, str] | None:
    """Fetch a page. Returns (final_url, html) for HTML responses, else None."""
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = await client.get(url)
        except httpx.HTTPError as exc:
            if attempt < MAX_RETRIES:
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            Actor.log.warning(f"Request failed: {url} ({type(exc).__name__})")
            return None

        if response.status_code in RETRY_STATUSES and attempt < MAX_RETRIES:
            await asyncio.sleep(1.5 * (attempt + 1))
            continue
        if response.status_code != 200:
            Actor.log.warning(f"Skipped {url}: HTTP {response.status_code}")
            return None
        content_type = response.headers.get("content-type", "").lower()
        if content_type and "html" not in content_type:
            return None
        return str(response.url), response.text
    return None


async def crawl_site(
    start_url: str,
    client: httpx.AsyncClient,
    max_pages: int,
    max_depth: int,
    max_concurrency: int,
    http_fallback: bool = False,
) -> list[tuple[str, str]]:
    """Crawl one site breadth-first. Returns (page_url, email) pairs in crawl order."""
    site = host_key(start_url)
    semaphore = asyncio.Semaphore(max_concurrency)
    visited: set[str] = set()
    frontier = [start_url]
    found: list[tuple[str, str]] = []
    pages_fetched = 0

    async def process(url: str):
        async with semaphore:
            return await fetch_html(client, url)

    for depth in range(max_depth + 1):
        batch = []
        for url in frontier:
            if url not in visited and pages_fetched + len(batch) < max_pages:
                visited.add(url)
                batch.append(url)
        if not batch:
            break
        pages_fetched += len(batch)

        results = await asyncio.gather(*(process(url) for url in batch))

        if depth == 0 and results[0] is None and http_fallback:
            # The input had no scheme and HTTPS failed: try plain HTTP once.
            http_url = "http://" + start_url[len("https://"):]
            Actor.log.info(f"HTTPS failed, trying {http_url}")
            visited.add(http_url)
            results = [await process(http_url)]

        next_frontier: list[str] = []
        for result in results:
            if result is None:
                continue
            final_url, html = result
            if host_key(final_url) != site and depth == 0:
                # Homepage redirected to another host (e.g. a new domain): follow it.
                site = host_key(final_url)
            soup = BeautifulSoup(html, "html.parser")

            if depth < max_depth:
                for a in soup.find_all("a", href=True):
                    link = normalize_link(final_url, a.get("href"))
                    if link and host_key(link) == site and link not in visited:
                        next_frontier.append(link)

            for email in extract_emails(soup):
                found.append((final_url, email))

        # Stable order, no duplicates.
        frontier = sorted(dict.fromkeys(next_frontier))
        Actor.log.info(
            f"[{site}] depth {depth}: {len(batch)} page(s) requested, "
            f"{len(frontier)} new link(s) queued"
        )

    Actor.log.info(f"[{site}] done: {pages_fetched} page(s) requested")
    return found


async def create_proxy_url(proxy_input: dict | None) -> str | None:
    if not proxy_input:
        return None
    try:
        proxy_configuration = await Actor.create_proxy_configuration(
            actor_proxy_input=proxy_input
        )
    except Exception as exc:  # noqa: BLE001 - proxy is optional, keep running without it
        Actor.log.warning(f"Proxy not available, continuing without proxy: {exc}")
        return None
    if proxy_configuration is None:
        return None
    return await proxy_configuration.new_url()


def group_label(index: int) -> str:
    start = (index // GROUP_SIZE) * GROUP_SIZE + 1
    return f"{start}-{start + GROUP_SIZE - 1}"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


async def main() -> None:
    async with Actor:
        input_data = await Actor.get_input() or {}

        raw_urls: list[str] = []
        for key in URL_INPUT_KEYS:
            raw_urls = coerce_urls(input_data.get(key))
            if raw_urls:
                break

        # (url, http_fallback): URLs typed without a scheme start on HTTPS
        # and fall back to HTTP if the homepage does not answer.
        start_urls: list[tuple[str, bool]] = []
        for url in dict.fromkeys(u.strip() for u in raw_urls):
            has_scheme = url.lower().startswith(("http://", "https://"))
            if not has_scheme:
                url = f"https://{url}"
            if urlparse(url).netloc:
                start_urls.append((url, not has_scheme))
            else:
                Actor.log.warning(f"Ignored invalid URL: {url}")

        if not start_urls:
            await Actor.fail(
                status_message='No valid URL in the input. Fill in "Website URLs".'
            )
            return

        max_pages = int_input(input_data, "maxPagesPerSite", DEFAULT_MAX_PAGES_PER_SITE, 1, 5000)
        max_depth = int_input(input_data, "maxDepth", DEFAULT_MAX_DEPTH, 0, 5)
        max_concurrency = int_input(input_data, "maxConcurrency", DEFAULT_MAX_CONCURRENCY, 1, 50)
        proxy_url = await create_proxy_url(input_data.get("proxyConfiguration"))

        Actor.log.info(
            f"{len(start_urls)} site(s), up to {max_pages} page(s) per site, "
            f"depth {max_depth}, concurrency {max_concurrency}, "
            f"proxy {'on' if proxy_url else 'off'}"
        )

        seen_emails: set[str] = set()
        all_rows: list[dict] = []

        async with httpx.AsyncClient(
            headers=HEADERS,
            follow_redirects=True,
            timeout=REQUEST_TIMEOUT,
            proxy=proxy_url,
            limits=httpx.Limits(max_connections=max_concurrency * 2),
        ) as client:
            for site_number, (start_url, http_fallback) in enumerate(start_urls, start=1):
                await Actor.set_status_message(
                    f"Crawling site {site_number}/{len(start_urls)}: {start_url}"
                )
                try:
                    pairs = await crawl_site(
                        start_url, client, max_pages, max_depth, max_concurrency, http_fallback
                    )
                except Exception as exc:  # noqa: BLE001 - one bad site must not stop the run
                    Actor.log.exception(f"Failed to crawl {start_url}: {exc}")
                    continue

                # Each email is stored (and charged) once per run.
                site_rows = []
                for page_url, email in pairs:
                    if email in seen_emails:
                        continue
                    seen_emails.add(email)
                    index = len(all_rows) + len(site_rows)
                    site_rows.append({"email": email, "url": page_url, "group": group_label(index)})

                if site_rows:
                    await Actor.push_data(site_rows)
                    all_rows.extend(site_rows)
                Actor.log.info(f"[{start_url}] {len(site_rows)} new unique email(s)")

        if not all_rows:
            Actor.log.info("No email address found on the input websites.")
            await Actor.set_status_message("Finished: no email address found.")
            return

        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=["url", "email", "group"], extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_rows)
        await Actor.set_value("emails.csv", buffer.getvalue(), content_type="text/csv")

        Actor.log.info(f"Saved {len(all_rows)} unique email(s) to the dataset and emails.csv")
        await Actor.set_status_message(f"Finished: {len(all_rows)} unique email(s) found.")


if __name__ == "__main__":
    asyncio.run(main())
