from gamebot import images
from gamebot.feeds import parse_youtube_feed

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
 <title>Kanał</title>
 <entry>
  <id>yt:video:abc123</id>
  <yt:videoId>abc123</yt:videoId>
  <title>Nowy film o Switch 2</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=abc123"/>
  <author><name>Kuba Gra</name></author>
  <published>2026-12-20T10:00:00+00:00</published>
  <media:group><media:thumbnail url="https://i.ytimg.com/vi/abc123/hqdefault.jpg" width="480" height="360"/></media:group>
 </entry>
</feed>"""


def test_parse_youtube_feed():
    (video,) = parse_youtube_feed(FEED)
    assert video.id == "abc123"
    assert video.title == "Nowy film o Switch 2"
    assert video.author == "Kuba Gra"
    assert video.thumbnail.endswith("hqdefault.jpg")


def test_cards_render():
    assert images.welcome_card("Łukasz Żółć", "Serwer", 12, None).startswith(b"\x89PNG")
    assert images.rank_card("Kuba", None, 3, 50, 255, 1, 600).startswith(b"\x89PNG")
    badge = images.nintendo_badge("Kuba", None, [images.BadgeGame("Mario Kart 8 Deluxe", 600, "dziś")], 600, 1)
    assert badge.startswith(b"\x89PNG")
