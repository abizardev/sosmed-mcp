"""Shared Playwright adapter base: persistent profile, shared Meta context, challenge stop.

One persistent Chromium context per profile dir, refcounted so Instagram and Threads
(which share the Meta session) can open the same profile without a profile lock clash.
"""
from __future__ import annotations

import asyncio
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from playwright.async_api import BrowserContext, Page, TimeoutError as PwTimeout, async_playwright


class ChallengeDetected(RuntimeError):
    pass


@dataclass(slots=True)
class Post:
    url: str
    author: str = ""
    caption: str = ""


# profile_dir -> (context, refcount); one playwright driver for all contexts
_contexts: dict[Path, tuple[BrowserContext, int]] = {}
_pw = None
_pool_lock = asyncio.Lock()


async def acquire_context(
    profile_dir: Path,
    headless: bool,
    args: list[str] | None = None,
    env: dict[str, str] | None = None,
) -> BrowserContext:
    global _pw
    async with _pool_lock:
        if profile_dir in _contexts:
            ctx, refs = _contexts[profile_dir]
            _contexts[profile_dir] = (ctx, refs + 1)
            return ctx
        if _pw is None:
            _pw = await async_playwright().start()
        profile_dir.mkdir(parents=True, exist_ok=True)
        ctx = await _pw.chromium.launch_persistent_context(
            str(profile_dir),
            headless=headless,
            viewport={"width": 1280, "height": 900},
            locale="en-US",
            args=args or None,
            env=env or None,
        )
        _contexts[profile_dir] = (ctx, 1)
        return ctx


async def release_context(profile_dir: Path) -> None:
    global _pw
    async with _pool_lock:
        ctx, refs = _contexts[profile_dir]
        if refs > 1:
            _contexts[profile_dir] = (ctx, refs - 1)
            return
        del _contexts[profile_dir]
        await ctx.close()
        if not _contexts and _pw is not None:
            await _pw.stop()
            _pw = None


class BrowserAdapter(ABC):
    platform = ""
    home = ""
    feed_js = ""
    feed_selector = ""
    challenge_markers: tuple[str, ...] = (
        "challenge",
        "captcha",
        "suspicious",
        "/accounts/login",
        "/login",
        "/checkpoint",
        "account/access",
    )

    def __init__(
        self,
        account: str,
        profiles_dir: Path,
        headless: bool = False,
        launch_args: list[str] | None = None,
        launch_env: dict[str, str] | None = None,
    ):
        self.account = account
        self.headless = headless
        self.profiles_dir = profiles_dir
        self.launch_args = launch_args or []
        self.launch_env = launch_env or {}
        self._ctx: BrowserContext | None = None
        self._page: Page | None = None

    def profile_dir(self) -> Path:
        return self.profiles_dir / f"{self.platform}-{self.account}"

    async def _ensure_context(self) -> BrowserContext:
        if self._ctx is None:
            self._ctx = await acquire_context(
                self.profile_dir(),
                self.headless,
                None if self.headless else self.launch_args,
                None if self.headless else self.launch_env,
            )
        return self._ctx

    async def page(self) -> Page:
        if self._page is None:
            ctx = await self._ensure_context()
            self._page = await ctx.new_page()
        return self._page

    async def close(self) -> None:
        if self._page is not None:
            try:
                await self._page.close()
            except Exception:
                pass  # page may already be gone after a browser crash
            self._page = None
        if self._ctx is not None:
            # context shared with another adapter stays alive via refcount
            await release_context(self.profile_dir())
            self._ctx = None

    async def goto(self, url: str, timeout: int = 45000) -> Page:
        p = await self.page()
        await p.goto(url, wait_until="domcontentloaded", timeout=timeout)
        await p.wait_for_timeout(1500)
        await self.check_challenge()
        return p

    async def check_challenge(self) -> None:
        # URL only: page titles carry post text (e.g. X), which can contain "challenge" by accident.
        p = await self.page()
        url = p.url.lower()
        if any(k in url for k in self.challenge_markers):
            raise ChallengeDetected(f"{self.platform}: challenge at {p.url}")

    async def scroll(self, n: int) -> tuple[bool, str]:
        p = await self.goto(self.home)
        for _ in range(n):
            await p.mouse.wheel(0, random.randint(500, 900))
            await p.wait_for_timeout(random.randint(1800, 4500))
            await self.check_challenge()
        return True, f"scrolled {n}"

    async def _goto_feed(self) -> None:
        await self.goto(self.home)
        p = await self.page()
        try:
            await p.wait_for_selector(self.feed_selector, timeout=15000)
        except PwTimeout:
            pass  # empty/blocked feed: feed_read returns [] and caller sees it

    async def feed_read(self, n: int = 10) -> list[Post]:
        if n < 1:
            return []
        await self._goto_feed()
        p = await self.page()
        return to_posts(await p.evaluate(self.feed_js, n))

    async def import_cookies(self, cookies: list[dict]) -> int:
        """Load Cookie-Editor style JSON cookies into this profile."""
        ctx = await self._ensure_context()
        converted = [x for x in (to_playwright_cookie(c) for c in cookies) if x]
        if converted:
            await ctx.add_cookies(converted)
        return len(converted)

    @abstractmethod
    async def logged_in(self) -> bool: ...

    @abstractmethod
    async def like(self, url: str) -> tuple[bool, str]: ...

    @abstractmethod
    async def comment(self, url: str, text: str) -> tuple[bool, str]: ...

    @abstractmethod
    async def follow(self, handle: str) -> tuple[bool, str]: ...


async def read_cookie(adapter: BrowserAdapter, url: str, names: tuple[str, ...]) -> bool:
    ctx = await adapter._ensure_context()
    cookies = await ctx.cookies(url)
    return any(c["name"] in names for c in cookies)


SAME_SITE = {"lax": "Lax", "strict": "Strict", "none": "None", "no_restriction": "None", "unspecified": "Lax"}


def to_playwright_cookie(c: dict) -> dict | None:
    """Cookie-Editor export row -> Playwright add_cookies shape."""
    if not c.get("name") or c.get("value") is None or not c.get("domain"):
        return None
    cookie = {
        "name": str(c["name"]),
        "value": str(c["value"]),
        "domain": str(c["domain"]),
        "path": str(c.get("path") or "/"),
        "httpOnly": bool(c.get("httpOnly")),
        "secure": bool(c.get("secure", True)),
        "sameSite": SAME_SITE.get(str(c.get("sameSite") or "").lower(), "Lax"),
    }
    exp = c.get("expirationDate")
    if exp:
        cookie["expires"] = float(exp)
    return cookie


def to_posts(raw: list[dict]) -> list[Post]:
    return [
        Post(url=r.get("url", ""), author=r.get("author", ""), caption=r.get("caption", ""))
        for r in raw
        if r.get("url")
    ]


__all__ = [
    "BrowserAdapter",
    "ChallengeDetected",
    "Post",
    "PwTimeout",
    "read_cookie",
    "to_playwright_cookie",
    "to_posts",
]
