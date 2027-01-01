"""Threads adapter. Reuses the Instagram profile dir: one manual IG login in that
browser context covers threads.net too (Meta session), no second login needed."""
from __future__ import annotations

from pathlib import Path

from .base import PwTimeout, read_cookie
from .instagram import InstagramAdapter

FEED_JS = """
(n) => {
  const seen = new Set(); const out = [];
  for (const a of document.querySelectorAll('a[href*="/post/"]')) {
    const href = a.href.split('?')[0];
    if (seen.has(href)) continue;
    seen.add(href);
    const box = a.closest('div[data-pressable-container]') || a.closest('article') || a.parentElement;
    const text = (box?.innerText || '').replace(/\\s+/g, ' ').slice(0, 400);
    const m = href.match(/\\/@([^/]+)/) || href.match(/threads\\.(?:net|com)\\/([^/]+)\\/post/);
    out.push({url: href, author: m ? m[1] : '', caption: text});
    if (out.length >= n) break;
  }
  return out;
}
"""


class ThreadsAdapter(InstagramAdapter):
    platform = "threads"
    home = "https://www.threads.net/"
    feed_js = FEED_JS
    feed_selector = 'a[href*="/post/"]'
    challenge_markers = ("challenge", "captcha", "suspicious")

    def profile_dir(self) -> Path:
        return self.profiles_dir / f"instagram-{self.account}"

    async def logged_in(self) -> bool:
        # threads.net redirects to threads.com; the session cookie may live on either domain.
        return await read_cookie(self, "https://www.threads.net", ("sessionid",)) or await read_cookie(
            self, "https://www.threads.com", ("sessionid",)
        )

    async def like(self, url: str) -> tuple[bool, str]:
        p = await self.goto(url)
        try:
            await p.locator('svg[title="Like"], svg[title="Unlike"]').first.wait_for(timeout=12000)
        except PwTimeout:
            return False, "like button not found (selectors changed?)"
        if await p.locator('svg[title="Unlike"]').count():
            return True, "already liked"
        await p.locator('svg[title="Like"]').first.click(timeout=8000)
        await p.wait_for_timeout(900)
        if await p.locator('svg[title="Unlike"]').count():
            return True, "liked"
        return False, "click did not register"

    async def comment(self, url: str, text: str) -> tuple[bool, str]:
        p = await self.goto(url)
        reply = p.locator('svg[title="Reply"]')
        if await reply.count() and await p.locator('[contenteditable="true"]').count() == 0:
            await reply.first.click(timeout=8000)
        box = p.locator('[contenteditable="true"], textarea').last
        await box.wait_for(timeout=8000)
        await box.click()
        await box.type(text, delay=40)
        btn = p.get_by_role("button", name="Post", exact=True)
        if await btn.count():
            await btn.first.click(timeout=8000)
        else:
            await box.press("Enter")
        await p.wait_for_timeout(2000)
        if await p.get_by_text(text[:40]).count():
            return True, "replied"
        return False, "reply submitted but not visible"

    async def follow(self, handle: str) -> tuple[bool, str]:
        user = handle.lstrip("@")
        p = await self.goto(f"https://www.threads.net/@{user}")
        btn = p.get_by_role("button", name="Follow", exact=True)
        if await btn.count() == 0:
            if await p.get_by_role("button", name="Following", exact=True).count():
                return True, "already following"
            return False, "follow button not found (selectors changed?)"
        await btn.first.click(timeout=8000)
        await p.wait_for_timeout(1200)
        return True, "followed"
