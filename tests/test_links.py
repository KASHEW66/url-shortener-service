import pytest

from shortener.links import LinkError, validate_alias, validate_url


@pytest.mark.parametrize("url", [
    "https://example.com",
    "http://sub.example.co.in/path?q=1#frag",
    "https://93.184.216.34/page",
])
def test_valid_urls(url):
    assert validate_url(url) == url


@pytest.mark.parametrize("url, message", [
    ("", "required"),
    ("ftp://example.com/file", "only http"),
    ("javascript:alert(1)", "only http"),
    ("https://", "no host"),
    ("http://localhost:5000/admin", "local"),
    ("http://127.0.0.1/", "private"),
    ("http://10.0.0.5/", "private"),
    ("http://192.168.1.1/", "private"),
    ("http://169.254.169.254/latest/meta-data", "private"),
    ("http://[::1]/", "private"),
    ("https://user:pass@example.com", "credentials"),
    ("https://intranet/", "full domain"),
    ("https://example.com/a b", "spaces"),
    ("https://example.com/" + "a" * 2100, "longer"),
])
def test_rejected_urls(url, message):
    with pytest.raises(LinkError, match=message):
        validate_url(url)


def test_cannot_shorten_own_links():
    with pytest.raises(LinkError, match="already a short link"):
        validate_url("https://sh.rt/abc1234", own_host="sh.rt")


def test_alias_rules():
    assert validate_alias("diwali-sale_25") == "diwali-sale_25"
    for bad in ["ab", "-start", "has space", "a" * 33, "api", "HealthZ"]:
        with pytest.raises(LinkError):
            validate_alias(bad)
