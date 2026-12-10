import pytest

from vra.sources.youtube import parse_iso_duration, parse_retention_report, parse_video_resource


def test_iso_duration():
    assert parse_iso_duration("PT9M6S") == 546
    assert parse_iso_duration("PT1H2M3S") == 3723
    assert parse_iso_duration("PT45S") == 45
    assert parse_iso_duration("P1DT1S") == 86401
    with pytest.raises(ValueError):
        parse_iso_duration("9 minutes")


def test_video_resource():
    resp = {
        "items": [
            {
                "snippet": {"title": "Film", "publishedAt": "2026-12-03T17:00:00Z", "channelId": "UC1"},
                "contentDetails": {"duration": "PT2M"},
            }
        ]
    }
    meta = parse_video_resource(resp, "abc")
    assert meta.title == "Film"
    assert meta.duration_s == 120
    with pytest.raises(ValueError):
        parse_video_resource({"items": []}, "abc")


def test_retention_report_to_seconds():
    resp = {
        "columnHeaders": [
            {"name": "elapsedVideoTimeRatio"},
            {"name": "audienceWatchRatio"},
            {"name": "relativeRetentionPerformance"},
        ],
        "rows": [[0.5, 0.4, 0.5], [0.0, 1.05, 0.6], [1.0, 0.2, 0.4]],
    }
    c = parse_retention_report(resp, 200.0, "abc")
    assert c.t == [0.0, 100.0, 200.0]
    assert c.retention == [1.05, 0.4, 0.2]  # > 1 kept: rewatches
    assert c.relative_performance == [0.6, 0.5, 0.4]
    assert c.source == "youtube:abc"


def test_retention_report_empty():
    with pytest.raises(ValueError, match="krzywej"):
        parse_retention_report({"columnHeaders": [], "rows": []}, 10, "abc")


def test_youtube_stats():
    from vra.sources.youtube import parse_stats_report

    resp = {
        "items": [
            {
                "snippet": {"title": "T", "publishedAt": "2026-01-01T00:00:00Z"},
                "contentDetails": {"duration": "PT1M"},
                "statistics": {
                    "viewCount": "1200",
                    "likeCount": "80",
                    "commentCount": "5",
                    "favoriteCount": "0",
                },
            }
        ]
    }
    assert parse_video_resource(resp, "abc").stats == {"views": 1200, "likes": 80, "comments": 5}
    report = {
        "columnHeaders": [{"name": "views"}, {"name": "shares"}, {"name": "estimatedMinutesWatched"}],
        "rows": [[1200, 14, 30]],
    }
    assert parse_stats_report(report) == {"views": 1200, "shares": 14, "total_watch_time_s": 1800}
    assert parse_stats_report({"rows": []}) == {}


def test_youtube_thumbnail_pick():
    resp = {
        "items": [
            {
                "snippet": {
                    "title": "T",
                    "publishedAt": "2026-01-01T00:00:00Z",
                    "thumbnails": {
                        "high": {"url": "https://i.ytimg.com/vi/abc/hq.jpg"},
                        "default": {"url": "d"},
                    },
                },
                "contentDetails": {"duration": "PT1M"},
            }
        ]
    }
    assert parse_video_resource(resp, "abc").thumbnail_url == "https://i.ytimg.com/vi/abc/hq.jpg"
