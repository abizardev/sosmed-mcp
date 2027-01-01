"""socwarm MCP server: warmup tools for instagram, threads, facebook, x, tiktok."""
from __future__ import annotations

import json
import random
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastmcp import FastMCP

from .config import DB_PATH, PLATFORMS, PROFILES_DIR, Config
from .engine import Engine, QuotaExceeded
from .platform import ADAPTERS
from .platform.base import BrowserAdapter, ChallengeDetected, Post
from .store import Store

cfg = Config()
store = Store(DB_PATH)
engine = Engine(cfg, store)
_adapters: dict[tuple[str, str], BrowserAdapter] = {}

ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_-]+$")
HANDLE_RE = re.compile(r"^@?[A-Za-z0-9_.]+$")
PLATFORM_HOSTS = {
    "instagram": ("instagram.com",),
    "threads": ("threads.net", "threads.com"),
    "facebook": ("facebook.com",),
    "x": ("x.com", "twitter.com"),
    "tiktok": ("tiktok.com",),
}


def check_platform(platform: str) -> str:
    p = platform.lower().strip()
    if p not in PLATFORMS:
        raise ValueError(f"unknown platform {platform!r}; one of {', '.join(PLATFORMS)}")
    return p


def resolve_account(platform: str, account: str | None) -> str:
    acc = account or cfg.accounts[platform]
    if not ACCOUNT_RE.fullmatch(acc):
        raise ValueError("account must match [A-Za-z0-9_-]+")
    return acc


def adapter_for(platform: str, account: str) -> BrowserAdapter:
    key = (platform, account)
    if key not in _adapters:
        _adapters[key] = ADAPTERS[platform](
            account,
            PROFILES_DIR,
            headless=cfg.headless,
            launch_args=cfg.launch_args,
            launch_env=cfg.launch_env,
        )
    return _adapters[key]


def check_url(platform: str, url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https"):
        raise ValueError("post_url must start with http(s)://")
    if not any(host == d or host.endswith("." + d) for d in PLATFORM_HOSTS[platform]):
        raise ValueError(f"post_url host {host!r} is not a {platform} host")
    return url


def check_handle(handle: str) -> str:
    h = handle.strip()
    if not HANDLE_RE.fullmatch(h):
        raise ValueError("handle must match [A-Za-z0-9_.]+")
    return h


@asynccontextmanager
async def lifespan(_: FastMCP):
    yield
    for ad in list(_adapters.values()):
        await ad.close()
    _adapters.clear()
    store.close()


mcp = FastMCP("socwarm", lifespan=lifespan)


@mcp.tool
async def login(platform: str, account: str | None = None) -> dict:
    """Open a headed browser on the platform home. Log in manually there, then call status to verify."""
    p = check_platform(platform)
    acc = resolve_account(p, account)
    ad = adapter_for(p, acc)
    if ad.headless:
        return {"ok": False, "detail": "headless=true in config.json; set false to log in"}
    async with engine.lock:
        await ad.goto(ad.home)
        logged = await ad.logged_in()
    return {
        "ok": True,
        "platform": p,
        "account": acc,
        "logged_in": logged,
        "detail": "browser opened; log in manually if needed" if not logged else "already logged in",
    }


@mcp.tool
async def import_cookies(platform: str, cookies: str, account: str | None = None) -> dict:
    """Load a Cookie-Editor JSON export (array text or path to a .json file) into the platform profile."""
    p = check_platform(platform)
    acc = resolve_account(p, account)
    text = cookies.strip()
    if len(text) < 4096 and not text.startswith("[") and Path(text).is_file():
        text = Path(text).read_text()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"cookies is not valid JSON: {exc}") from exc
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        raise ValueError("cookies JSON must be an array of cookie objects")
    ad = adapter_for(p, acc)
    async with engine.lock:
        n = await ad.import_cookies(data)
        logged = await ad.logged_in()
    return {"platform": p, "account": acc, "imported": n, "logged_in": logged}


@mcp.tool
async def status(platform: str | None = None, account: str | None = None) -> dict:
    """Per-platform: session loaded?, logged in?, blocked?, today's quota used/limit, last actions."""
    platforms = [check_platform(platform)] if platform else list(PLATFORMS)
    out: dict[str, Any] = {}
    for p in platforms:
        acc = resolve_account(p, account)
        ad = _adapters.get((p, acc))
        row: dict[str, Any] = {
            "account": acc,
            "session": "open",
            "blocked": store.status(p, acc) == "blocked",
            "quota": {a: f"{store.today_count(p, acc, a)}/{lim}" for a, lim in cfg.limits[p].items()},
        }
        if ad is not None:
            try:
                async with engine.lock:
                    row["logged_in"] = await ad.logged_in()
            except Exception as exc:
                row["logged_in"] = f"error: {exc}"
        else:
            row["session"] = "not loaded"
        out[p] = row
    out["dry_run"] = cfg.dry_run
    out["recent"] = store.recent(10)
    return out


@mcp.tool
async def feed_read(platform: str, account: str | None = None, n: int = 10) -> list[dict]:
    """Read the current home feed: list of {url, author, caption}."""
    p = check_platform(platform)
    acc = resolve_account(p, account)
    ad = adapter_for(p, acc)
    try:
        async with engine.lock:
            posts: list[Post] = await ad.feed_read(n)
    except ChallengeDetected:
        store.set_status(p, acc, "blocked")
        raise
    return [{"url": x.url, "author": x.author, "caption": x.caption} for x in posts]


async def _write_action(platform: str, account: str, action: str, target: str, fn) -> dict:
    try:
        return await engine.run(platform, account, action, target, fn)
    except QuotaExceeded as exc:
        return {"ok": False, "code": "quota", "detail": str(exc)}
    except ChallengeDetected as exc:
        return {"ok": False, "code": "challenge", "detail": str(exc)}


@mcp.tool
async def act_like(platform: str, post_url: str, account: str | None = None) -> dict:
    """Like one post. In dry_run the action is only logged."""
    p = check_platform(platform)
    u = check_url(p, post_url)
    acc = resolve_account(p, account)
    return await _write_action(p, acc, "like", u, lambda: adapter_for(p, acc).like(u))


@mcp.tool
async def act_comment(platform: str, post_url: str, text: str, account: str | None = None) -> dict:
    """Comment on one post. Text is sent verbatim on the live account when dry_run=false."""
    if not text.strip():
        raise ValueError("comment text is empty")
    p = check_platform(platform)
    u = check_url(p, post_url)
    acc = resolve_account(p, account)
    return await _write_action(p, acc, "comment", u, lambda: adapter_for(p, acc).comment(u, text))


@mcp.tool
async def act_follow(platform: str, handle: str, account: str | None = None) -> dict:
    """Follow a profile by handle/username."""
    h = check_handle(handle)
    p = check_platform(platform)
    acc = resolve_account(p, account)
    return await _write_action(p, acc, "follow", h, lambda: adapter_for(p, acc).follow(h))


@mcp.tool
async def act_scroll(platform: str, account: str | None = None, n: int = 5) -> dict:
    """Scroll the home feed n times with human-ish waits."""
    if not 1 <= n <= 50:
        raise ValueError("n must be 1..50")
    p = check_platform(platform)
    acc = resolve_account(p, account)
    return await _write_action(p, acc, "scroll", "", lambda: adapter_for(p, acc).scroll(n))


@mcp.tool
async def warmup_run(
    platform: str,
    account: str | None = None,
    minutes: float = 5,
    like_ratio: float = 0.5,
) -> dict:
    """Run a timed warmup loop: read feed, like a random share of posts, scroll. Ends at time or quota."""
    if not 0.1 <= minutes <= 180:
        raise ValueError("minutes must be 0.1..180")
    if not 0.0 <= like_ratio <= 1.0:
        raise ValueError("like_ratio must be 0..1")
    p = check_platform(platform)
    acc = resolve_account(p, account)
    ad = adapter_for(p, acc)
    end = time.monotonic() + minutes * 60
    posts_seen = 0
    likes = 0
    stops = 0
    rounds = 0
    while time.monotonic() < end:
        rounds += 1
        try:
            async with engine.lock:
                posts = await ad.feed_read(5)
        except ChallengeDetected as exc:
            store.set_status(p, acc, "blocked")
            return {"ok": False, "stopped": str(exc), "posts_seen": posts_seen, "likes": likes}
        posts_seen += len(posts)
        quota_hit = False
        for post in posts:
            if time.monotonic() >= end:
                break
            if not post.url or random.random() >= like_ratio:
                continue
            r = await _write_action(p, acc, "like", post.url, lambda u=post.url: ad.like(u))
            likes += int(bool(r.get("ok")))
            if r.get("code") == "quota":
                quota_hit = True
                break
        if quota_hit:
            stops += 1
            break
        r = await _write_action(p, acc, "scroll", "", lambda: ad.scroll(random.randint(2, 4)))
        if not r.get("ok"):
            stops += 1
            break
    return {
        "ok": True,
        "platform": p,
        "account": acc,
        "minutes": minutes,
        "rounds": rounds,
        "posts_seen": posts_seen,
        "likes": likes,
        "stops": stops,
        "dry_run": cfg.dry_run,
    }


@mcp.tool
async def set_dry_run(enabled: bool) -> dict:
    """Turn dry_run on/off. dry_run=true logs likes/comments/follows without sending them."""
    cfg.set_dry_run(enabled)
    return {"dry_run": cfg.dry_run}


@mcp.tool
async def reset_account(platform: str, account: str | None = None) -> dict:
    """Clear the blocked flag after a challenge was solved manually in a real browser."""
    p = check_platform(platform)
    acc = resolve_account(p, account)
    store.set_status(p, acc, "ok")
    return {"platform": p, "account": acc, "blocked": False}


if __name__ == "__main__":
    mcp.run()
