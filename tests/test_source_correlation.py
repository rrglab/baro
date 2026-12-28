from valo_baro.source_correlation import correlate_sources, url_key

def record(url, profile="tech", **extra):
    return {"url": url, "profile": profile, "source": "fixture",
            "evidence": {"standing": "unqualified_public_observation"}, **extra}

def test_correlate_keeps_sources_and_standing():
    a = record("https://EXAMPLE.org:443/item?utm_source=a&x=2#top")
    b = record("https://example.org/item?x=2", source="second")
    groups = correlate_sources([a,b])
    assert groups == [[a,b]]
    groups[0][0]["evidence"]["standing"] = "changed"
    assert a["evidence"]["standing"] == "unqualified_public_observation"

def test_do_not_conflate_sources():
    base = "https://example.org/item"
    records = [record(base), record(base, "finance"), record(base+"?id=2"),
               record(base+"/"), record(base, url_is_fallback=True),
               record(base, None), record(base, evidence={"timestamp_kind":"chart_snapshot"}),
               record("https://u:p@example.org/item"), record("https://example.org:bad/item")]
    assert len(correlate_sources(records)) == len(records)
    assert url_key("https://example.org/item?a=1&b=2") != url_key("https://example.org/item?b=2&a=1")
    assert url_key("http://example.org/item") != url_key(base)
