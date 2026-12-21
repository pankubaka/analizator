from gamebot.automod_rules import SpamTracker, check_content, domain_allowed, find_bad_word
from gamebot.guild_config import AutomodConfig


def test_invites_blocked():
    cfg = AutomodConfig()
    assert check_content("wbijajcie discord.gg/abc123", 0, cfg).rule == "invite"
    assert check_content("https://discord.com/invite/xyz", 0, cfg).rule == "invite"
    assert check_content("zwykła wiadomość", 0, cfg) is None


def test_links_allowlist():
    cfg = AutomodConfig(block_links=True)
    assert check_content("https://www.youtube.com/watch?v=1", 0, cfg) is None
    assert check_content("https://m.youtube.com/watch?v=1", 0, cfg) is None
    assert check_content("https://evil.example/x", 0, cfg).rule == "link"
    assert domain_allowed("clips.twitch.tv", ["twitch.tv"])
    assert not domain_allowed("nottwitch.tv", ["twitch.tv"])


def test_bad_words_variants():
    words = ["kurwa", "idiota"]
    assert find_bad_word("ty IDIOTA", words)
    assert find_bad_word("k u r w a", words)
    assert find_bad_word("kurw@", ["kurw@"])
    assert find_bad_word("zwykłe zdanie", words) is None
    assert find_bad_word("idio t a", words)


def test_caps_and_mentions():
    cfg = AutomodConfig()
    assert check_content("TO JEST BARDZO GŁOŚNA WIADOMOŚĆ", 0, cfg).rule == "caps"
    assert check_content("OK", 0, cfg) is None
    assert check_content("hej", 6, cfg).rule == "mentions"


def test_spam_tracker():
    tracker = SpamTracker()
    hits = [tracker.hit(1, 2, limit=3, window=5, now=float(i) * 0.5) for i in range(4)]
    assert hits == [False, False, False, True]
    # window expired
    assert tracker.hit(1, 2, limit=3, window=5, now=100.0) is False
