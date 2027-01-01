from .base import BrowserAdapter, ChallengeDetected, Post
from .facebook import FacebookAdapter
from .instagram import InstagramAdapter
from .threads import ThreadsAdapter
from .tiktok import TikTokAdapter
from .x import XAdapter

ADAPTERS: dict[str, type[BrowserAdapter]] = {
    "instagram": InstagramAdapter,
    "threads": ThreadsAdapter,
    "facebook": FacebookAdapter,
    "x": XAdapter,
    "tiktok": TikTokAdapter,
}
