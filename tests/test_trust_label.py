from nflbet.models.props import UNVALIDATED_LABEL, trust_label


def test_unsupported_market_always_labelled_unvalidated():
    for has_price in (True, False):
        assert trust_label("receptions", {"receiving_yards", "passing_tds"}, has_price) == UNVALIDATED_LABEL
        assert trust_label("rushing_yards", set(), has_price) == UNVALIDATED_LABEL


def test_supported_market_labels_never_claim_an_edge():
    for has_price in (True, False):
        label = trust_label("receiving_yards", {"receiving_yards"}, has_price)
        assert "UNVALIDATED" not in label and ("not yet proven" in label or "no edge evidence" in label)
