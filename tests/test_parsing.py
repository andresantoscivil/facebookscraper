import pytest

from community_scout.parsing import (
    clean_title,
    parse_group_url,
    parse_member_count,
    parse_posts_per_day,
    parse_privacy,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Public group · 412K members", 412_000),
        ("1.2M members", 1_200_000),
        ("12,345 total members", 12_345),
        ("23.400 members", 23_400),
        ("Join 950 members today", 950),
        ("4.3K members · 10 posts a day", 4_300),
        ("no count here", None),
        (None, None),
    ],
)
def test_parse_member_count(text: str | None, expected: int | None) -> None:
    assert parse_member_count(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("80+ posts a day", 80.0),
        ("14 posts a week", 2.0),
        ("1.5K posts a month", 50.0),
        ("0.1 posts a day", 0.1),
        ("members only", None),
    ],
)
def test_parse_posts_per_day(text: str, expected: float | None) -> None:
    assert parse_posts_per_day(text) == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://www.facebook.com/groups/BassAnglersTX/",
            ("bassanglerstx", "https://www.facebook.com/groups/BassAnglersTX/"),
        ),
        (
            "https://m.facebook.com/groups/123456/permalink/987/?ref=share",
            ("123456", "https://www.facebook.com/groups/123456/"),
        ),
        (
            "https://fb.com/groups/MyGroupName/",
            ("mygroupname", "https://www.facebook.com/groups/MyGroupName/"),
        ),
        (
            "https://l.facebook.com/l.php?u=https%3A%2F%2Fwww.facebook.com%2Fgroups%2Fx%2F",
            ("x", "https://www.facebook.com/groups/x/"),
        ),
        ("https://www.facebook.com/groups/discover/", None),
        ("https://www.facebook.com/basspro/", None),
        ("https://example.com/groups/abc", None),
    ],
)
def test_parse_group_url(url: str, expected: tuple[str, str] | None) -> None:
    assert parse_group_url(url) == expected


def test_parse_privacy_and_title() -> None:
    assert parse_privacy("PRIVATE") == "private"
    assert parse_privacy("Public group") == "public"
    assert parse_privacy("") == "unknown"
    assert clean_title("Bass Fishing USA | Facebook") == "Bass Fishing USA"
    assert clean_title("Texas Bass - Facebook") == "Texas Bass"
