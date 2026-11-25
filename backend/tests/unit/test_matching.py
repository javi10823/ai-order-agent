from __future__ import annotations

from sqlalchemy import select

from app.domain.matching import match, normalize
from app.domain.models import Customer, Product


def _products(session):
    return list(session.scalars(select(Product)))


def _customers(session):
    return list(session.scalars(select(Customer)))


def test_normalize_strips_accents_punctuation_stopwords():
    assert normalize("  Etiopía, ") == "etiopia"
    assert normalize("Café de Colombia") == "colombia"
    assert normalize("10 CAJAS de Brazil Coffee!") == "10 brazil"
    assert normalize("coffee") == ""


def test_product_exact_alias_es_and_en(session):
    ps = _products(session)
    for ref, sku in [("Brasil", "COF-BRA-001"), ("Brazil coffee", "COF-BRA-001"), ("Etiopía", "COF-ETH-001"),
                     ("etiopia", "COF-ETH-001"), ("Perú", "COF-PER-001"), ("mezcla de la casa", "COF-BLD-001"),
                     ("house coffee", "COF-BLD-001")]:
        r = match(ref, ps)
        assert r.status == "found", ref
        assert r.record.sku == sku


def test_product_exact_name_and_token_containment(session):
    ps = _products(session)
    assert match("House Blend", ps).record.sku == "COF-BLD-001"
    r = match("brazilian santos beans", ps)  # alias 'brazilian' is contained in the reference
    assert r.status == "found" and r.record.sku == "COF-BRA-001"
    assert match("honduras", ps).matches[0].match_type == "alias"


def test_central_america_is_ambiguous(session):
    for ref in ("Centroamérica", "central america"):
        r = match(ref, _products(session))
        assert r.status == "ambiguous"
        assert {c.record.sku for c in r.matches} == {"COF-GUA-001", "COF-HND-001"}


def test_unknown_and_empty_product(session):
    ps = _products(session)
    assert match("kenya", ps).status == "not_found"
    assert match("", ps).status == "not_found"
    assert match(None, ps).status == "not_found"
    assert match("coffee boxes", ps).status == "not_found"  # only stop words


def test_inactive_product_excluded(session):
    ps = _products(session)
    peru = next(p for p in ps if p.sku == "COF-PER-001")
    peru.active = False
    r = match("Perú", ps)
    assert r.status == "inactive" and r.record is None


def test_customer_matching(session):
    cs = _customers(session)
    assert match("Distribuidora Norte", cs).record.name == "Northern Coffee Distribution"
    assert match("northern", cs).record.discount_bps == 1000
    assert match("Urban Cafe", cs).record.name == "Urban Café Group"
    assert match("Central Coffee", cs).record.name == "Central Coffee Company"
    assert match("independent", cs).record.discount_bps == 0
    assert match("Acme Corp", cs).status == "not_found"


def test_customer_inactive(session):
    cs = _customers(session)
    next(c for c in cs if c.name.startswith("Urban")).active = False
    assert match("Urban Café", cs).status == "inactive"


def test_rank_alias_beats_token_containment(session):
    ps = _products(session)
    # "house" == normalized alias 'house coffee' (alias rank) and is only a token of 'house blend' name.
    r = match("house", ps)
    assert r.status == "found" and r.matches[0].match_type == "alias"
