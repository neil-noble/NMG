import contextlib
import json
import urllib.error
from datetime import datetime, timezone

import pytest

import powerbi_upload as up

URL = "https://acct.example/c/ohs.json?se=2028-01-02T00%3A00%3A00Z&sig=TOPSECRET"


@pytest.fixture
def feed(tmp_path):
    p = tmp_path / "f.json"
    p.write_text(json.dumps({"version": 1, "tables": {"Kpis": []}}), encoding="utf-8")
    return p


def sender(*results):
    calls, left = [], list(results)

    def send(request, timeout):
        calls.append(request)
        r = left.pop(0)
        if isinstance(r, Exception):
            raise r
        return contextlib.nullcontext()
    return send, calls


def http(code):
    return urllib.error.HTTPError(URL, code, "no", {}, None)


def test_sends_the_whole_file_as_one_put(feed):
    send, calls = sender(None)
    assert up.upload(feed, URL, send) == feed.stat().st_size
    assert calls[0].get_method() == "PUT" and calls[0].data == feed.read_bytes()
    assert calls[0].get_header("X-ms-blob-type") == "BlockBlob"


def test_retries_a_server_or_network_fault(feed):
    send, calls = sender(http(503), OSError("reset"), None)
    up.upload(feed, URL, send, wait=lambda s: None)
    assert len(calls) == 3


def test_a_refused_key_is_not_retried(feed):
    send, calls = sender(http(403), None)
    with pytest.raises(urllib.error.HTTPError):
        up.upload(feed, URL, send, wait=lambda s: None)
    assert len(calls) == 1


def test_an_empty_feed_never_replaces_a_good_one(tmp_path):
    p = tmp_path / "f.json"
    p.write_text('{"version": 1, "tables": {}}', encoding="utf-8")
    send, calls = sender(None)
    with pytest.raises(ValueError):
        up.upload(p, URL, send)
    assert not calls


def test_plain_http_is_refused(feed):
    with pytest.raises(ValueError):
        up.upload(feed, URL.replace("https", "http"), sender(None)[0])


def test_days_left():
    assert up.days_left(URL, datetime(2027, 12, 23, tzinfo=timezone.utc)) == 10
    assert up.days_left("https://a/b") is None


def test_failure_never_prints_the_address(feed, monkeypatch, capsys):
    def boom(path, url):
        raise ValueError(url)
    monkeypatch.setattr(up, "upload", boom)
    assert up.main([str(feed)], {"POWERBI_BLOB_URL": URL}) == 1
    out = capsys.readouterr().out
    assert "::warning::" in out and "TOPSECRET" not in out and "acct" not in out


def test_no_address_means_nothing_to_do(feed):
    assert up.main([str(feed)], {}) == 0
