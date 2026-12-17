from pathlib import Path

from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.glossary import get_glossary, load_glossary


def test_rrf_rewards_items_ranked_well_in_both_lists() -> None:
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "c", "d"]], k=60)
    order = [item for item, _ in fused]
    assert order[0] == "b"  # 2nd + 1st beats 1st + absent
    assert set(order) == {"a", "b", "c", "d"}


def test_rrf_scores_follow_the_formula() -> None:
    fused = dict(reciprocal_rank_fusion([["x"], ["y", "x"]], k=60))
    assert fused["x"] == 1 / 61 + 1 / 62
    assert fused["y"] == 1 / 61


def test_rrf_handles_empty_lists() -> None:
    assert reciprocal_rank_fusion([[], []]) == []
    assert [i for i, _ in reciprocal_rank_fusion([["only"], []])] == ["only"]


def test_glossary_expands_acronyms_to_their_synonyms() -> None:
    extra = get_glossary().expand("Who may remove a LOTO lock?")
    assert "lockout tagout" in extra
    assert "energy isolation" in extra
    assert "LOTO" not in extra  # never repeats a term already in the query


def test_glossary_matches_whole_terms_only() -> None:
    # "BA" (breathing apparatus) must not fire inside "BAND" or "basic".
    assert "breathing apparatus" not in get_glossary().expand("The bund band is basic")
    assert "breathing apparatus" in get_glossary().expand("Is BA required?")


def test_glossary_is_data_driven(tmp_path: Path) -> None:
    custom = tmp_path / "g.yaml"
    custom.write_text("groups:\n  - [MOC, management of change]\n", encoding="utf-8")
    assert load_glossary(custom).expand("Was an MOC raised?") == ["management of change"]


def test_glossary_links_the_two_spellings_of_the_emergency_number() -> None:
    # Postgres splits "9-1-1" into the terms 9, -1, -1 but keeps "911" whole, so neither
    # spelling matches the other in keyword search without this group (ADR-086).
    assert "9-1-1" in get_glossary().expand("What was said on the 911 call?")
    assert "911" in get_glossary().expand("Who called 9-1-1?")
    assert "9-1-1" not in get_glossary().expand("Unit 9110 tripped")
