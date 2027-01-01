"""Instagram adapter. Selectors are live-DOM dependent; when one breaks the tool
returns ok=False with the reason instead of raising, and the action is logged."""
from __future__ import annotations

from .base import BrowserAdapter, read_cookie

FEED_JS = """
(n) => {
  const seen = new Set(); const out = [];
  for (const a of document.querySelectorAll('article a[href*="/p/"], article a[href*="/reel/"]')) {
    const href = a.href.split('?')[0];
    if (seen.has(href)) continue;
    seen.add(href);
    const art = a.closest('article');
    const text = (art?.innerText || '').replace(/\\s+/g, ' ').slice(0, 400);
    const m = href.match(/instagram\\.com\\/([^/]+)\\/(?:p|reel)\\//);
    const h = art?.querySelector('a[href^="/"][href$="/"]');
    const author = m ? m[1] : (h ? h.getAttribute('href').replace(/\\//g, '') : '');
    out.push({url: href, author: author, caption: text});
    if (out.length >= n) break;
  }
  return out;
}
"""


class InstagramAdapter(BrowserAdapter):
    platform = "instagram"
    home = "https://www.instagram.com/"
    feed_js = FEED_JS
    feed_selector = "article"

    async def logged_in(self) -> bool:
        return await read_cookie(self, "https://www.instagram.com", ("sessionid",))

    async def like(self, url: str) -> tuple[bool, str]:
        p = await self.goto(url)
        if await p.locator('svg[aria-label="Unlike"]').count():
            return True, "already liked"
        svg = p.locator('svg[aria-label="Like"]')
        if await svg.count() == 0:
            return False, "like button not found (selectors changed?)"
        await svg.first.click(timeout=8000)
        await p.wait_for_timeout(700)
        if await p.locator('svg[aria-label="Unlike"]').count():
            return True, "liked"
        return False, "click did not register"

    async def comment(self, url: str, text: str) -> tuple[bool, str]:
        p = await self.goto(url)
        ta = p.locator("textarea")
        if await ta.count() == 0:
            btn = p.locator('svg[aria-label="Comment"]')
            if await btn.count() == 0:
                return False, "comment box not found (selectors changed?)"
            await btn.first.click(timeout=8000)
        ta = p.locator("textarea").last
        await ta.wait_for(timeout=8000)
        await ta.fill(text)
        await ta.press("Enter")
        await p.wait_for_timeout(2000)
        if await p.get_by_text(text[:40]).count():
            return True, "commented"
        return False, "comment submitted but not visible"

    async def follow(self, handle: str) -> tuple[bool, str]:
        user = handle.lstrip("@")
        p = await self.goto(f"https://www.instagram.com/{user}/")
        btn = p.get_by_role("button", name="Follow", exact=True)
        if await btn.count() == 0:
            if await p.get_by_role("button", name="Following", exact=True).count():
                return True, "already following"
            return False, "follow button not found (private/blocked/selector?)"
        await btn.first.click(timeout=8000)
        await p.wait_for_timeout(1200)
        return True, "followed"
