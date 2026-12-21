"""Pure automod rules, testable without Discord."""

import re
import time
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass

from gamebot.guild_config import AutomodConfig

INVITE_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:discord(?:app)?\.com/invite|discord\.gg|dsc\.gg)/[\w-]+",
    re.IGNORECASE,
)
URL_RE = re.compile(r"https?://([^\s/:?#]+)", re.IGNORECASE)

# Common letter substitutions used to dodge word filters.
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})


@dataclass(frozen=True)
class Violation:
    rule: str
    reason: str


def normalize(text: str) -> str:
    """Lowercase, strip Polish diacritics and leetspeak so filters catch variants."""
    text = text.lower().replace("ł", "l")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.translate(_LEET)


def domain_allowed(domain: str, allowed: list[str]) -> bool:
    domain = domain.lower().removeprefix("www.")
    return any(domain == a or domain.endswith("." + a) for a in (d.lower() for d in allowed))


def find_bad_word(content: str, bad_words: list[str]) -> str | None:
    if not bad_words:
        return None
    norm = normalize(content)
    squashed = re.sub(r"[^a-z0-9]", "", norm)
    words = set(re.findall(r"[a-z0-9]+", norm))
    for raw in bad_words:
        word = normalize(raw.strip())
        if not word:
            continue
        if word in words:
            return raw
        # Catch "k u r w a" / "k.u.r.w.a" for longer words, where false positives are rare.
        if len(word) >= 5 and word in squashed:
            return raw
    return None


def check_content(content: str, mention_count: int, config: AutomodConfig) -> Violation | None:
    if config.block_invites and INVITE_RE.search(content):
        return Violation("invite", "zaproszenia na inne serwery są zabronione")

    if config.block_links:
        for domain in URL_RE.findall(content):
            if not domain_allowed(domain, config.allowed_domains):
                return Violation("link", f"link do niedozwolonej domeny ({domain})")

    word = find_bad_word(content, config.bad_words)
    if word:
        return Violation("bad_word", "niedozwolone słownictwo")

    if config.max_mentions and mention_count > config.max_mentions:
        return Violation("mentions", f"za dużo oznaczeń ({mention_count})")

    letters = [ch for ch in content if ch.isalpha()]
    if config.caps_ratio and len(letters) >= config.caps_min_length:
        upper = sum(1 for ch in letters if ch.isupper())
        if upper / len(letters) >= config.caps_ratio:
            return Violation("caps", "nadmiar wielkich liter")
    return None


class SpamTracker:
    """Sliding-window message counter per (guild, user)."""

    def __init__(self) -> None:
        self._events: dict[tuple[int, int], deque[float]] = defaultdict(deque)

    def hit(self, guild_id: int, user_id: int, limit: int, window: float, now: float | None = None) -> bool:
        """Record a message; return True when the user exceeded ``limit`` messages in ``window`` s."""
        now = time.monotonic() if now is None else now
        events = self._events[(guild_id, user_id)]
        events.append(now)
        while events and now - events[0] > window:
            events.popleft()
        if len(events) > limit:
            events.clear()
            return True
        return False
