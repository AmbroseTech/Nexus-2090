import asyncio
import re
import time
from html import unescape
from typing import Literal
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup
from pydantic import Field
from sqlalchemy import func, select, text

from nexus.errors import PermissionDenied, RateLimited, ToolFailure, ToolTimeout
from nexus.models import Source
from nexus.security import injection_hits, public_addresses
from nexus.tools.base import In, Out, ToolContext

MAX_BYTES = 2_000_000


class SourceOut(Out):
    ref: str
    title: str
    url: str
    excerpt: str
    provider: str
    flagged: bool = False


async def safe_request(ctx: ToolContext, method: str, url: str, *, json=None, max_hops: int = 4) -> httpx.Response:
    """HTTP client for untrusted URLs. Connects to the address that was checked, so DNS cannot be rebound."""
    for _ in range(max_hops):
        host, addrs = await asyncio.to_thread(public_addresses, url)
        u = httpx.URL(url)
        ip = addrs[0]
        async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=6), trust_env=False) as c:
            req = c.build_request(
                method,
                u.copy_with(host=ip),
                json=json,
                headers={"Host": u.netloc.decode(), "User-Agent": ctx.settings.http_user_agent},
                extensions={"sni_hostname": host},
            )
            try:
                r = await c.send(req, stream=True)
                body = b""
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                await r.aclose()
            except httpx.TimeoutException as e:
                raise ToolTimeout(f"{host} did not answer in time") from e
            except httpx.HTTPError as e:
                raise ToolFailure(f"Request to {host} failed: {type(e).__name__}") from e
        headers = {
            k: v for k, v in r.headers.items() if k not in ("content-encoding", "content-length", "transfer-encoding")
        }
        res = httpx.Response(r.status_code, headers=headers, content=body, request=httpx.Request(method, url))
        if res.is_redirect and "location" in res.headers:
            url = urljoin(url, res.headers["location"])
            if method != "GET":
                raise ToolFailure("Redirects are not followed for write requests")
            continue
        if res.status_code == 429:
            ra = res.headers.get("retry-after", "")
            raise RateLimited(f"{host} asked us to slow down", float(ra) if ra.isdigit() else 15)
        return res
    raise ToolFailure("Too many redirects")


async def _json(ctx: ToolContext, url: str) -> dict:
    r = await safe_request(ctx, "GET", url)
    if r.status_code >= 400:
        raise ToolFailure(f"{urlsplit(url).hostname} returned HTTP {r.status_code}")
    return r.json()


def _q(params: dict) -> str:
    return str(httpx.QueryParams(params))


def _clean(t: str | None, n: int = 900) -> str:
    t = unescape(re.sub(r"<[^>]+>", " ", t or ""))
    return re.sub(r"\s+", " ", t).strip()[:n]


async def _wikipedia(ctx, q, n):
    d = await _json(
        ctx,
        "https://en.wikipedia.org/w/api.php?"
        + _q(
            {
                "action": "query",
                "generator": "search",
                "gsrsearch": q,
                "gsrlimit": n,
                "prop": "extracts|info",
                "exintro": 1,
                "explaintext": 1,
                "exlimit": n,
                "inprop": "url",
                "format": "json",
            }
        ),
    )
    pages = sorted((d.get("query", {}).get("pages") or {}).values(), key=lambda p: p.get("index", 99))
    return [(p["title"], p["fullurl"], _clean(p.get("extract"))) for p in pages if p.get("extract")]


async def _hackernews(ctx, q, n):
    d = await _json(
        ctx,
        "https://hn.algolia.com/api/v1/search?" + _q({"query": q, "tags": "story", "hitsPerPage": n}),
    )
    out = []
    for h in d.get("hits", []):
        body = _clean(h.get("story_text"), 700)
        meta = f"Hacker News story, {h.get('points') or 0} points, {h.get('num_comments') or 0} comments, {(h.get('created_at') or '')[:10]}."
        out.append(
            (
                h.get("title") or "Untitled",
                f"https://news.ycombinator.com/item?id={h['objectID']}",
                f"{h.get('title')}. {meta} {body}".strip(),
            )
        )
    return out


async def _github(ctx, q, n):
    d = await _json(ctx, "https://api.github.com/search/repositories?" + _q({"q": q, "per_page": n, "sort": "stars"}))
    return [
        (
            r["full_name"],
            r["html_url"],
            f"{r['full_name']}: {_clean(r.get('description'), 400)} "
            f"({r['stargazers_count']} stars, {r['open_issues_count']} open issues, language {r.get('language')}, updated {r['updated_at'][:10]})",
        )
        for r in d.get("items", [])
    ]


async def _searxng(ctx, q, n):
    # Operator-configured host, so it may be on the private network.
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(ctx.settings.searxng_url.rstrip("/") + "/search", params={"q": q, "format": "json"})
        r.raise_for_status()
        return [(x["title"], x["url"], _clean(x.get("content"))) for x in r.json().get("results", [])[:n]]


PROVIDERS = {"wikipedia": _wikipedia, "hackernews": _hackernews, "github": _github, "searxng": _searxng}


def enabled_providers(settings) -> list[str]:
    names = [p for p in settings.search_providers if p in PROVIDERS and p != "searxng"]
    return (["searxng"] if settings.searxng_url else []) + names


async def save_source(ctx: ToolContext, title: str, url: str, excerpt: str, provider: str) -> SourceOut:
    """Register retrieved content and give it a citation reference unique inside the mission."""
    async with ctx.db.session() as s:
        await s.execute(text("select pg_advisory_xact_lock(hashtext(:m))"), {"m": ctx.mission_id})
        row = (
            await s.execute(select(Source).where(Source.mission_id == ctx.mission_id, Source.url == url))
        ).scalar_one_or_none()
        if row is None:
            n = (await s.execute(select(func.count()).where(Source.mission_id == ctx.mission_id))).scalar_one()
            row = Source(
                mission_id=ctx.mission_id,
                ref=f"S{n + 1}",
                url=url,
                title=title[:300],
                excerpt=excerpt,
                provider=provider,
                flagged=bool(injection_hits(excerpt)),
            )
            s.add(row)
        elif len(excerpt) > len(row.excerpt):
            row.excerpt = excerpt
            row.flagged = row.flagged or bool(injection_hits(excerpt))
        await s.commit()
        return SourceOut(
            ref=row.ref, title=row.title, url=row.url, excerpt=excerpt, provider=row.provider, flagged=row.flagged
        )


class SearchIn(In):
    query: str = Field(min_length=2, max_length=200, description="2 to 6 keywords")
    source: Literal["all", "wikipedia", "hackernews", "github", "searxng"] = "all"


class SearchOut(Out):
    results: list[SourceOut]
    unavailable: list[str] = []


async def web_search(ctx: ToolContext, a: SearchIn) -> SearchOut:
    names = enabled_providers(ctx.settings)
    if a.source != "all":
        if a.source not in names:
            raise ToolFailure(f"Search provider '{a.source}' is not enabled. Enabled: {', '.join(names) or 'none'}")
        names = [a.source]
    if not names:
        raise ToolFailure("No search provider is configured; web research is unavailable")
    if a.source == "all" and "searxng" in names:
        # General web results are far more relevant; the narrow providers are the fallback.
        try:
            found = await _searxng(ctx, a.query, 6)
        except (httpx.HTTPError, ValueError, KeyError):
            found = []
        if found:
            return SearchOut(results=[await save_source(ctx, t, u, x, "searxng") for t, u, x in found])
    per = 3 if len(names) > 1 else 5
    got = await asyncio.gather(*(PROVIDERS[n](ctx, a.query, per) for n in names), return_exceptions=True)
    results, bad, errors = [], [], []
    for name, res in zip(names, got, strict=True):
        if isinstance(res, BaseException):
            bad.append(f"{name}: {res}")
            errors.append(res)
            continue
        for title, url, excerpt in res:
            results.append(await save_source(ctx, title, url, excerpt, name))
    if errors and len(errors) == len(names):
        raise errors[0] if isinstance(errors[0], (RateLimited, ToolFailure)) else ToolFailure("; ".join(bad))
    return SearchOut(results=results, unavailable=bad)


_robots: dict[str, tuple[float, RobotFileParser]] = {}


async def _robots_allow(ctx: ToolContext, url: str) -> bool:
    u = urlsplit(url)
    base = f"{u.scheme}://{u.netloc}"
    hit = _robots.get(base)
    if not hit or time.monotonic() - hit[0] > 3600:
        rp = RobotFileParser()
        try:
            r = await safe_request(ctx, "GET", base + "/robots.txt")
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except (ToolFailure, RateLimited):
            rp.parse([])
        hit = (time.monotonic(), rp)
        _robots[base] = hit
    return hit[1].can_fetch(ctx.settings.http_user_agent, url)


class FetchIn(In):
    url: str = Field(max_length=2000)


class FetchOut(Out):
    status: int
    source: SourceOut


async def http_get(ctx: ToolContext, a: FetchIn) -> FetchOut:
    if not await _robots_allow(ctx, a.url):
        raise PermissionDenied(f"robots.txt disallows fetching {a.url}")
    r = await safe_request(ctx, "GET", a.url)
    if r.status_code >= 400:
        raise ToolFailure(f"HTTP {r.status_code} from {a.url}")
    kind = r.headers.get("content-type", "")
    if "html" in kind:
        soup = BeautifulSoup(r.text, "html.parser")
        for t in soup(["script", "style", "nav", "footer", "header", "noscript", "svg", "form"]):
            t.decompose()
        title = soup.title.get_text(strip=True) if soup.title else a.url
        body = re.sub(r"\s+", " ", (soup.find("main") or soup.find("article") or soup).get_text(" ")).strip()
    elif kind.startswith(("text/", "application/json", "application/xml")):
        title, body = a.url, r.text
    else:
        raise ToolFailure(f"Unsupported content type: {kind or 'unknown'}")
    return FetchOut(status=r.status_code, source=await save_source(ctx, title, a.url, body[:4000], "http"))


class PostIn(In):
    url: str = Field(max_length=2000)
    payload: dict


class PostOut(Out):
    status: int
    body: str


async def http_post(ctx: ToolContext, a: PostIn) -> PostOut:
    r = await safe_request(ctx, "POST", a.url, json=a.payload)
    return PostOut(status=r.status_code, body=r.text[:2000])
