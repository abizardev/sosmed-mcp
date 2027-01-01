"""X / Twitter adapter. Manual login in persistent profile (auth_token cookie)."""
from __future__ import annotations

from .base import BrowserAdapter, read_cookie

FEED_JS = """
(n) => {
  const out = [];
  for (const art of document.querySelectorAll('article[data-testid="tweet"]')) {
    const timeLink = art.querySelector('a[href*="/status/"] time');
    const link = timeLink ? timeLink.closest('a') : art.querySelector('a[href*="/status/"]');
    if (!link) continue;
    const text = (art.querySelector('[data-testid="tweetText"]')?.innerText || '').replace(/\\s+/g, ' ').slice(0, 400);
    const um = art.querySelector('div[data-testid="User-Name"] a[href^="/"]');
    out.push({url: link.href, author: um ? um.getAttribute('href').slice(1) : '', caption: text});
    if (out.length >= n) break;
  }
  return out;
}
"""


class XAdapter(BrowserAdapter):
    platform = "x"
    home = "https://x.com/home"
    feed_js = FEED_JS
    feed_selector = 'article[data-testid="tweet"]'

    async def logged_in(self) -> bool:
        return await read_cookie(self, "https://x.com", ("auth_token",))

    async def like(self, url: str) -> tuple[bool, str]:
        p = await self.goto(url)
        try:
            await p.locator('[data-testid="like"], [data-testid="unlike"]').first.wait_for(timeout=15000)
        except PwTimeout:
            return False, "like button not found (selectors changed?)"
        if await p.locator('[data-testid="unlike"]').count():
            return True, "already liked"
        await p.locator('[data-testid="like"]').first.click(timeout=8000)
        await p.wait_for_timeout(700)
        if await p.locator('[data-testid="unlike"]').count():
            return True, "liked"
        return False, "click did not register"

    async def comment(self, url: str, text: str) -> tuple[bool, str]:
        p = await self.goto(url)
        btn = p.locator('[data-testid="reply"]')
        try:
            await btn.first.wait_for(timeout=15000)
        except PwTimeout:
            return False, "reply button not found (selectors changed?)"
        await btn.first.click(timeout=8000, force=True)
        box = p.locator('[data-testid="tweetTextarea_0"]')
        await box.wait_for(timeout=8000)
        await box.fill(text)
        post = p.locator('[data-testid="tweetButtonInline"], [data-testid="tweetButton"]')
        if await post.count() == 0:
            return False, "reply submit button not found"
        await post.first.click(timeout=8000, force=True)
        await p.wait_for_timeout(2000)
        if await p.get_by_text(text[:40]).count():
            return True, "replied"
        return False, "reply submitted but not visible"

    async def follow(self, handle: str) -> tuple[bool, str]:
        user = handle.lstrip("@")
        p = await self.goto(f"https://x.com/{user}")
        if await p.locator('[data-testid$="-unfollow"]').count():
            return True, "already following"
        btn = p.locator('[data-testid$="-follow"]').first
        if await btn.count() == 0:
            return False, "follow button not found (selectors changed?)"
        await btn.click(timeout=8000)
        await p.wait_for_timeout(1200)
        if await p.locator('[data-testid$="-unfollow"]').count():
            return True, "followed"
        return False, "click did not register"
