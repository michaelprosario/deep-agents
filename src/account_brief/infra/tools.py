from __future__ import annotations

import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urlparse

import httpx
from google import genai
from google.genai import types

from .config import Settings

USER_AGENT = "Mozilla/5.0 (compatible; account-brief-agent/0.1)"

# name -> (category, [regexes matched against HTML / script URLs], [header regexes "Header: pattern"])
TECH_SIGNATURES: dict[str, tuple[str, list[str], list[str]]] = {
    "Salesforce": ("CRM", [r"salesforce\.com", r"force\.com", r"pardot\.com"], []),
    "HubSpot": ("Marketing/CRM", [r"js\.hs-scripts\.com", r"hubspot\.com", r"hs-analytics"], []),
    "Marketo": ("Marketing automation", [r"marketo\.(?:com|net)", r"munchkin"], []),
    "Segment": ("Analytics", [r"cdn\.segment\.com", r"segment\.io"], []),
    "Google Analytics": ("Analytics", [r"google-analytics\.com", r"googletagmanager\.com/gtag"], []),
    "Google Tag Manager": ("Tag management", [r"googletagmanager\.com/gtm\.js"], []),
    "Mixpanel": ("Analytics", [r"cdn\.mxpnl\.com", r"mixpanel\.com"], []),
    "Amplitude": ("Analytics", [r"amplitude\.com"], []),
    "Hotjar": ("Analytics", [r"static\.hotjar\.com"], []),
    "Intercom": ("Support/chat", [r"widget\.intercom\.io", r"intercomcdn"], []),
    "Drift": ("Support/chat", [r"js\.driftt\.com"], []),
    "Zendesk": ("Support", [r"zdassets\.com", r"zendesk\.com"], []),
    "Stripe": ("Payments", [r"js\.stripe\.com"], []),
    "Shopify": ("E-commerce", [r"cdn\.shopify\.com", r"myshopify\.com"], []),
    "WordPress": ("CMS", [r"/wp-content/", r"/wp-includes/"], []),
    "Webflow": ("CMS", [r"webflow\.com", r"data-wf-site"], []),
    "Contentful": ("CMS", [r"ctfassets\.net"], []),
    "React": ("Frontend", [r"data-reactroot", r"__NEXT_DATA__", r"react(?:\.min)?\.js"], []),
    "Next.js": ("Frontend", [r"/_next/static/", r"__NEXT_DATA__"], ["x-powered-by: next\\.js"]),
    "Vue.js": ("Frontend", [r"vue(?:\.min)?\.js", r"data-v-[0-9a-f]{6,}"], []),
    "Angular": ("Frontend", [r"ng-version", r"angular(?:\.min)?\.js"], []),
    "Cloudflare": ("CDN/Security", [r"cdnjs\.cloudflare\.com"], ["server: cloudflare", "cf-ray: ."]),
    "Fastly": ("CDN", [], ["x-served-by: cache-", "via: .*varnish"]),
    "Akamai": ("CDN", [r"akamaihd\.net"], ["server: akamai"]),
    "AWS CloudFront": ("CDN", [r"cloudfront\.net"], ["x-amz-cf-id: .", "via: .*cloudfront"]),
    "Amazon S3": ("Hosting", [r"s3\.amazonaws\.com"], ["server: amazons3"]),
    "Vercel": ("Hosting", [], ["server: vercel", "x-vercel-id: ."]),
    "Netlify": ("Hosting", [], ["server: netlify"]),
    "nginx": ("Web server", [], ["server: nginx"]),
    "Apache": ("Web server", [], ["server: apache"]),
    "OneTrust": ("Consent", [r"cdn\.cookielaw\.org", r"onetrust"], []),
    "Okta": ("Identity", [r"okta\.com"], []),
    "Auth0": ("Identity", [r"auth0\.com"], []),
    "Sentry": ("Monitoring", [r"sentry\.io", r"browser\.sentry-cdn"], []),
    "Datadog": ("Monitoring", [r"datadoghq\.com"], []),
}


class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.title = ""
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "title":
            self._in_title = True
        elif tag in self._SKIP:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip_depth and data.strip():
            self.parts.append(data.strip())


def html_to_text(html: str) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(html)
    return parser.title.strip(), re.sub(r"\s+", " ", " ".join(parser.parts))


def trim(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"... [truncated {len(text) - limit} chars]"


def check_public_http_url(url: str) -> str | None:
    """Return an error message if the URL is not a public http(s) URL, else None."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "Only absolute http(s) URLs are allowed."
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror:
        return f"Could not resolve host {parsed.hostname}."
    for info in infos:
        if not ipaddress.ip_address(info[4][0]).is_global:
            return "Refusing to fetch non-public addresses."
    return None


def detect_signatures(html: str, headers: dict[str, str]) -> list[dict[str, str]]:
    header_blob = "\n".join(f"{k.lower()}: {v.lower()}" for k, v in headers.items())
    found: list[dict[str, str]] = []
    for name, (category, html_patterns, header_patterns) in TECH_SIGNATURES.items():
        seen_in = None
        for pattern in html_patterns:
            match = re.search(pattern, html, re.I)
            if match:
                seen_in = f"homepage HTML: '{match.group(0)[:60]}'"
                break
        if not seen_in:
            for pattern in header_patterns:
                if re.search(pattern, header_blob, re.I):
                    seen_in = f"HTTP header matching '{pattern}'"
                    break
        if seen_in:
            found.append({"technology": name, "category": category, "seen_in": seen_in})
    return found


def build_tools(settings: Settings) -> dict[str, Callable[..., str]]:
    """Create the research tools. Each returns trimmed text/JSON to keep context small."""
    client = genai.Client(api_key=settings.google_api_key)
    http = httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=settings.http_timeout,
        follow_redirects=True,
    )

    def _resolve_redirect(uri: str) -> str:
        if "vertexaisearch.cloud.google.com" not in uri:
            return uri
        try:
            response = http.head(uri, follow_redirects=False)
            return response.headers.get("location", uri)
        except httpx.HTTPError:
            return uri

    def web_search(query: str, recency: str = "any") -> str:
        """Search the web (Gemini with Google Search grounding) and return an answer plus source URLs.

        Args:
            query: A specific search query, e.g. 'Acme Corp funding announcement'.
            recency: 'month' for news from the last 30 days, 'year' for the last 12 months, or 'any'.
        """
        scope = {
            "month": " Only use sources published within the last 30 days.",
            "year": " Only use sources published within the last 12 months.",
        }.get(recency, "")
        prompt = (
            f"{query}\n\nAnswer concisely with specific facts and dates. "
            f"Do not speculate beyond what sources say.{scope}"
        )
        try:
            response = client.models.generate_content(
                model=settings.search_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.0,
                ),
            )
        except Exception as exc:
            return f"ERROR: search failed: {exc}"

        text = response.text or ""
        sources: list[dict[str, str]] = []
        candidates = response.candidates or []
        metadata = candidates[0].grounding_metadata if candidates else None
        for chunk in (metadata.grounding_chunks or []) if metadata else []:
            if chunk.web and chunk.web.uri:
                uri = chunk.web.uri
                if not any(existing["url"] == uri for existing in sources):
                    sources.append({"title": chunk.web.title or "", "url": uri})
        sources = sources[: settings.max_search_results]
        sources = [
            {"title": source["title"], "url": _resolve_redirect(source["url"])}
            for source in sources
        ]
        if not text and not sources:
            return "No results."
        return trim(json.dumps({"answer": text, "sources": sources}, indent=1), settings.max_tool_chars)

    def fetch_page(url: str) -> str:
        """Fetch a public web page and return its title and readable text (trimmed).

        Args:
            url: Absolute http(s) URL, e.g. a careers page or a news article.
        """
        error = check_public_http_url(url)
        if error:
            return f"ERROR: {error}"
        try:
            response = http.get(url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            return f"ERROR: could not fetch {url}: {exc}"
        if "html" not in response.headers.get("content-type", "html"):
            return f"ERROR: unsupported content type {response.headers.get('content-type')}"
        title, text = html_to_text(response.text)
        return f"URL: {response.url}\nTITLE: {title}\n\n{trim(text, settings.max_page_chars)}"

    def detect_tech_stack(domain: str) -> str:
        """Fingerprint a company's homepage HTML and HTTP headers for known technologies.

        Args:
            domain: Bare domain such as 'acme.com'.
        """
        url = f"https://{domain.strip().removeprefix('https://').removeprefix('http://').strip('/')}"
        error = check_public_http_url(url)
        if error:
            return f"ERROR: {error}"
        try:
            response = http.get(url)
        except httpx.HTTPError as exc:
            return f"ERROR: could not fetch {url}: {exc}"
        found = detect_signatures(response.text, dict(response.headers))
        return json.dumps(
            {"source_url": str(response.url), "technologies": found, "note": "Signatures only; absence is not proof."},
            indent=1,
        )

    return {"web_search": web_search, "fetch_page": fetch_page, "detect_tech_stack": detect_tech_stack}
