"""Publisher enforcement fails closed: source identity, provenance and an explicit grant decide, whatever the metadata-only setting says.
SYNTHETIC data only; no network (robots lookups are stubbed)."""
from types import SimpleNamespace

import pytest

from intelligence import collection_permissions as permissions

WIRE = "https://wire.example/a"


def src(source_id, name, url=None, rss_url=None, api_endpoint=None, source_type="rss"):
    return SimpleNamespace(source_id=source_id, source_name=name, url=url, rss_url=rss_url, api_endpoint=api_endpoint, source_type=source_type)


BASE = [src("ga", "Guardian Australia"), src("ws", "Synthetic Wire", url="https://wire.example/rss"),
        src("ng", "Google News - Synthetic", url="https://news.google.com/rss/search?q=synthetic")]
NAME_VARIANTS = ["Guardian Australia", "The Guardian", "Guardian", "the guardian", "GUARDIAN", "theguardian.com", "guardian.co.uk",
                 "Guardian UK", "Guardian US"]
URL_VARIANTS = ["https://www.theguardian.com/au/rss", "https://guardian.co.uk/rss", "https://feeds.theguardian.com/x"]
NOT_THE_PUBLISHER = ["Guardian Angel Security", "Trinidad Guardian", "Guardian Angel", "Guardians Weekly", "Port guardian"]
EVIDENCE_TITLES = ["Synthetic outage - The Guardian", "Synthetic outage | Guardian Australia", "Synthetic outage - Guardian",
                   "Synthetic outage - theguardian.com", "Synthetic outage (The Guardian)", "Synthetic outage - guardian.co.uk"]
NOT_EVIDENCE = ["Outage - Trinidad Guardian", "Guardian Angel Security expands", "Trinidad Guardian reports outage"]


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv(permissions.ENV, raising=False)
    monkeypatch.setattr(permissions, "_registry", lambda: list(BASE))
    permissions.forget_registry()
    yield
    permissions.forget_registry()


def use(monkeypatch, value="", registry=None):
    if registry is not None:
        monkeypatch.setattr(permissions, "_registry", lambda: list(registry))
    monkeypatch.setenv(permissions.ENV, value)
    permissions.forget_registry()


def row(title, url=WIRE, source="ws", **more):
    return {"source_id": source, "raw_title": title, "raw_summary": None, "canonical_url": url, **more}


# --- source identity by registered name -------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", NAME_VARIANTS)
def test_publisher_names_are_the_publisher_with_no_setting(monkeypatch, name):
    use(monkeypatch)
    assert permissions.publisher_unpermitted(name, None)


@pytest.mark.parametrize("name", NOT_THE_PUBLISHER)
def test_names_that_only_contain_the_word_are_not_the_publisher(monkeypatch, name):
    use(monkeypatch)
    assert not permissions.publisher_unpermitted(name, None)


@pytest.mark.parametrize("url", URL_VARIANTS)
def test_a_source_whose_address_is_the_publisher_is_the_publisher(monkeypatch, url):
    use(monkeypatch, registry=BASE + [src("feed", "Synthetic Feed", rss_url=url)])
    assert permissions.publisher_unpermitted("Synthetic Feed", "feed", (url,))


@pytest.mark.parametrize("url", ["https://guardian-angel.example/rss", "https://trinidadguardian.example/rss"])
def test_look_alike_addresses_are_not_the_publisher(monkeypatch, url):
    use(monkeypatch, registry=BASE + [src("feed", "Synthetic Feed", rss_url=url)])
    assert not permissions.publisher_unpermitted("Synthetic Feed", "feed", (url,))


# --- evidence in items: names, URLs and provenance -------------------------------------------------------------------

@pytest.mark.parametrize("title", EVIDENCE_TITLES)
def test_attribution_to_the_publisher_in_a_title_is_withheld_with_no_setting(monkeypatch, title):
    use(monkeypatch)
    assert permissions.withheld(row(title))


@pytest.mark.parametrize("url", URL_VARIANTS)
def test_a_publisher_address_is_withheld_with_no_setting(monkeypatch, url):
    use(monkeypatch)
    assert permissions.withheld(row("Synthetic outage", url=url))


def test_publisher_provenance_is_withheld_with_no_setting(monkeypatch):
    use(monkeypatch)
    assert permissions.withheld(row("Synthetic outage", provenance={"publisher_domain": "guardian.co.uk"}))
    assert permissions.withheld(row("Synthetic outage", publisher_family="The Guardian"))
    assert permissions.withheld(row("Synthetic outage", publisher_domain="theguardian.com"))


@pytest.mark.parametrize("title", NOT_EVIDENCE)
def test_other_outlets_and_look_alike_names_are_not_withheld(monkeypatch, title):
    use(monkeypatch)
    assert not permissions.withheld(row(title))


def test_look_alike_provenance_is_not_withheld(monkeypatch):
    use(monkeypatch)
    assert not permissions.withheld(row("Synthetic outage", publisher_family="Trinidad Guardian", provenance={"publisher_domain": "guardian-angel.example"}))


# --- the registry-name path: a source named for the publisher, without the Guardian Australia entry ----------------------

THE_GUARDIAN = src("tg", "The Guardian", rss_url="https://synthetic.example/feed")


def test_a_registered_publisher_source_is_refused_with_no_setting(monkeypatch):
    use(monkeypatch, registry=BASE + [THE_GUARDIAN])
    assert permissions.refusal(THE_GUARDIAN)
    assert permissions.publisher_unpermitted("The Guardian", "tg")


def test_its_rows_are_left_out_by_identity_alone(monkeypatch):
    use(monkeypatch, registry=BASE + [THE_GUARDIAN])
    assert permissions.mask_rows([row("Neutral headline", source="tg", raw_summary="Neutral text")]) == []
    assert permissions.mask_rows([{"source_name": "The Guardian", "raw_title": "Neutral headline"}]) == []


def test_its_items_are_withheld_when_they_carry_its_content(monkeypatch):
    use(monkeypatch, registry=BASE + [THE_GUARDIAN])
    assert permissions.withheld(row("Synthetic outage - The Guardian"))


def test_an_explicit_full_grant_for_it_is_honoured(monkeypatch):
    use(monkeypatch, "The Guardian=full", registry=BASE + [THE_GUARDIAN])
    assert permissions.refusal(THE_GUARDIAN) == ""
    assert [r["raw_title"] for r in permissions.mask_rows([row("Neutral headline", source="tg")])] == ["Neutral headline"]


def test_a_metadata_only_grant_is_not_a_grant_for_the_publisher(monkeypatch):
    use(monkeypatch, "The Guardian=metadata", registry=BASE + [THE_GUARDIAN])
    assert permissions.refusal(THE_GUARDIAN)


def test_metadata_and_ai_grant_lets_the_publisher_be_collected_as_before(monkeypatch):
    monkeypatch.setattr(permissions, "_robots", lambda url: (404, ""))
    use(monkeypatch, "The Guardian=metadata+ai", registry=BASE + [THE_GUARDIAN])
    assert permissions.refusal(THE_GUARDIAN) == ""


def test_a_publisher_source_matched_by_id_is_refused_when_its_name_is_unlisted(monkeypatch):
    use(monkeypatch, registry=BASE + [src("tg", "Synthetic Mirror", rss_url="https://synthetic.example/feed")])
    assert not permissions.publisher_unpermitted("Synthetic Mirror", "tg")
    assert permissions.publisher_unpermitted(None, "ga")


# --- unknown and ambiguous states fail closed -------------------------------------------------------------------------

def test_an_unreadable_registry_withholds_publisher_evidence(monkeypatch):
    def broken():
        raise OSError("registry unavailable")
    monkeypatch.setattr(permissions, "_registry", broken)
    monkeypatch.delenv(permissions.ENV, raising=False)
    permissions.forget_registry()
    assert permissions.withheld(row("Synthetic outage - The Guardian"))
    assert permissions.publisher_unpermitted("The Guardian", None)
    assert [r["raw_title"] for r in permissions.mask_rows([row("Neutral headline", source="ws")])] == ["Neutral headline"]


def test_no_registered_publisher_source_leaves_the_publisher_barred(monkeypatch):
    use(monkeypatch, registry=[src("ws", "Synthetic Wire"), src("ng", "Google News - Synthetic")])
    assert permissions.withheld(row("Synthetic outage - The Guardian"))
    assert not permissions.withheld(row("Synthetic outage - Synthetic Wire"))


@pytest.mark.parametrize("value", ["Guardian Australia=full,Guardian Australia=metadata", "ga=full,Guardian Australia=metadata",
                                   "Guardian Australia=full,Nonexistent Synthetic Source=metadata"])
def test_a_setting_that_cannot_be_trusted_grants_nothing(monkeypatch, value):
    use(monkeypatch, value)
    assert permissions.withheld(row("Synthetic outage - The Guardian"))
    assert permissions.publisher_unpermitted("Guardian Australia", "ga")


def test_one_name_for_two_registered_publishers_is_ambiguous_and_barred(monkeypatch):
    use(monkeypatch, "Guardian Australia=full", registry=BASE + [src("ga2", "Guardian Australia")])
    assert permissions.withheld(row("Synthetic outage - The Guardian"))


def test_every_publisher_source_must_be_granted(monkeypatch):
    use(monkeypatch, "Guardian Australia=metadata+ai", registry=BASE + [THE_GUARDIAN])
    assert permissions.withheld(row("Synthetic outage - The Guardian"))
    use(monkeypatch, "Guardian Australia=metadata+ai,The Guardian=metadata+ai", registry=BASE + [THE_GUARDIAN])
    assert not permissions.withheld(row("Synthetic outage - The Guardian"))


def test_a_granted_publisher_keeps_independent_reporting(monkeypatch):
    use(monkeypatch, "Guardian Australia=full")
    assert not permissions.withheld(row("Court rules - Synthetic Wire"))
    assert not permissions.withheld(row("Minister tells the Guardian a review is under way"))


# --- the no-setting baseline for everything that is not the publisher -----------------------------------------------

def test_unrelated_sources_are_unaffected_with_no_setting(monkeypatch):
    use(monkeypatch)
    assert permissions.refusal(BASE[1]) == ""
    assert permissions.ai_permitted("Synthetic Wire", "ws") is True
    assert permissions.is_metadata_only("Synthetic Wire", "ws") is False
    kept = permissions.mask_rows([row("Synthetic headline", source="ws", raw_summary="Synthetic text"),
                                  {"source_name": "Guardian Angel Security", "raw_title": "Synthetic headline"}])
    assert [r["raw_title"] for r in kept] == ["Synthetic headline", "Synthetic headline"]


def test_barred_urls_include_the_publisher_when_no_setting_is_given(monkeypatch):
    use(monkeypatch, registry=BASE + [THE_GUARDIAN])
    assert "https://synthetic.example/feed" in permissions.barred_urls()
    assert "https://wire.example/rss" not in permissions.barred_urls()
