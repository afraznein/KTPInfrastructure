"""Contract 1.3.0: the optional weapons and duels report sections."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from scripts import build_public_report_v1 as public


ROOT = Path(__file__).resolve().parents[2]
INPUTS = ROOT / "tests" / "fixtures" / "public_report_v1"
PACKET = ROOT / "development_candidate" / "public-report-v1"
SCHEMAS = PACKET / "schemas"
GOLDEN = PACKET / "fixtures" / "golden"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def inputs():
    return (
        load(INPUTS / "internal-analytics-v3.json"),
        load(INPUTS / "readiness.json"),
        load(INPUTS / "private-points-timeline.json"),
        load(INPUTS / "private-momentum-episodes.json"),
    )


WEAPONS = [
    {
        "player_name_at_match": "Bravo", "public_team_key": "team_b",
        "weapon": "mp40", "kills": 4, "headshots": 1, "damage_dealt": 400,
        "shots": 0, "hits": 0, "hit_groups": None,
    },
    {
        "player_name_at_match": "Alpha", "public_team_key": "team_a",
        "weapon": "garand", "kills": 5, "headshots": 2, "damage_dealt": 520,
        "shots": 30, "hits": 10,
        "hit_groups": {"head": 2, "chest": 3, "stomach": 1, "arms": 3, "legs": 1},
    },
]
DUELS = [
    {
        "killer_name_at_match": "Bravo", "killer_team_key": "team_b",
        "victim_name_at_match": "Alpha", "victim_team_key": "team_a",
        "kills": 4, "headshots": None,
    },
    {
        "killer_name_at_match": "Alpha", "killer_team_key": "team_a",
        "victim_name_at_match": "Bravo", "victim_team_key": "team_b",
        "kills": 5, "headshots": 2, "cross_team": True, "killer_id": 76561198000000000,
    },
]


def detailed(weapons=WEAPONS, duels=DUELS):
    analytics, readiness, timeline, episodes = inputs()
    if weapons is not None:
        analytics["weapons"] = deepcopy(weapons)
    if duels is not None:
        analytics["duels"] = deepcopy(duels)
    return analytics, readiness, timeline, episodes


def bundle(analytics, readiness, timeline, episodes):
    return public.build_bundle_documents(
        analytics, readiness, None, timeline, episodes, schema_dir=SCHEMAS,
    )


def test_without_detail_sections_the_bundle_is_still_contract_1_2_0_and_golden():
    documents = bundle(*inputs())
    assert {doc["contract_version"] for doc in documents.values()} == {"1.2.0"}
    assert "weapons" not in documents["public-report.json"]
    assert "duels" not in documents["public-report.json"]
    for name, document in documents.items():
        assert document == load(GOLDEN / name)


def test_detail_sections_move_the_whole_bundle_to_contract_1_3_0():
    documents = bundle(*detailed())
    assert {doc["contract_version"] for doc in documents.values()} == {"1.3.0"}
    report = documents["public-report.json"]
    golden = load(GOLDEN / "public-report.json")
    base = {k: v for k, v in report.items() if k not in public.DETAIL_SECTIONS}
    assert base == {**golden, "contract_version": "1.3.0"}


def test_weapon_rows_are_sanitized_ordered_and_derive_accuracy():
    report = bundle(*detailed())["public-report.json"]
    assert [(row["team_key"], row["name"], row["weapon"]) for row in report["weapons"]] == [
        ("team_a", "Alpha", "garand"), ("team_b", "Bravo", "mp40"),
    ]
    alpha, bravo = report["weapons"]
    assert alpha["raw_accuracy"] == pytest.approx(10 / 30)
    assert alpha["hit_groups"] == {"head": 2, "chest": 3, "stomach": 1, "arms": 3, "legs": 1}
    assert bravo["raw_accuracy"] is None
    assert bravo["hit_groups"] is None
    assert set(alpha) == {
        "name", "team_key", "weapon", "kills", "headshots", "damage_dealt",
        "shots", "hits", "raw_accuracy", "hit_groups",
    }


def test_duel_rows_drop_identifiers_and_derive_cross_team():
    report = bundle(*detailed())["public-report.json"]
    assert report["duels"] == [
        {
            "killer_name": "Alpha", "killer_team_key": "team_a",
            "victim_name": "Bravo", "victim_team_key": "team_b",
            "kills": 5, "headshots": 2, "cross_team": True,
        },
        {
            "killer_name": "Bravo", "killer_team_key": "team_b",
            "victim_name": "Alpha", "victim_team_key": "team_a",
            "kills": 4, "headshots": None, "cross_team": True,
        },
    ]
    serialized = json.dumps(report)
    assert "killer_id" not in serialized
    assert "76561198000000000" not in serialized


def test_one_section_alone_is_allowed_and_an_empty_section_is_kept():
    report = bundle(*detailed(weapons=[], duels=None))["public-report.json"]
    assert report["contract_version"] == "1.3.0"
    assert report["weapons"] == []
    assert "duels" not in report


def test_team_kill_duels_are_marked_not_cross_team():
    analytics, readiness, timeline, episodes = detailed(weapons=None, duels=[])
    analytics["players"].append({
        **deepcopy(analytics["players"][0]), "player_name_at_match": "Charlie",
        "kills": 0, "deaths": 0, "headshots": 0, "damage_dealt": 0,
        "damage_taken": 0, "shots": 0, "hits": 0, "raw_accuracy": None,
        "plus_minus": None, "damage_differential": None,
    })
    for team in analytics["teams"]:
        for metric in public.BOX_METRICS + ("players",):
            team.pop(metric, None)
    analytics["duels"] = [{
        "killer_name_at_match": "Alpha", "killer_team_key": "team_a",
        "victim_name_at_match": "Charlie", "victim_team_key": "team_a", "kills": 1,
    }]
    report = public.build_public_report(analytics, readiness)
    assert report["duels"][0]["cross_team"] is False


@pytest.mark.parametrize("mutate, message", [
    (lambda a: a["weapons"][0].update(player_name_at_match="Nobody"), "does not match a player"),
    (lambda a: a["weapons"][0].update(public_team_key="team_a"), "does not match a player"),
    (lambda a: a["weapons"][0].update(weapon="STEAM_0:1:1234"), "safe public token"),
    (lambda a: a["weapons"][0].update(weapon="https://x"), "safe public token"),
    (lambda a: a["weapons"][0].update(kills=-1), "must be >="),
    (lambda a: a["weapons"][0].update(kills=None), "is required"),
    (lambda a: a["weapons"][0].update(hit_groups={"head": 1}), "every hit group"),
    (lambda a: a["duels"][0].update(victim_name_at_match="Nobody"), "does not match a player"),
    (lambda a: a["duels"][1].update(cross_team=False), "cross_team disagrees"),
    (lambda a: a["duels"][0].update(kills=1_000_001), "must be <="),
    (lambda a: a.update(weapons={"not": "a list"}), "must be a list"),
])
def test_builder_rejects_bad_detail_input(mutate, message):
    analytics, readiness, timeline, episodes = detailed()
    mutate(analytics)
    with pytest.raises(public.PublicContractError, match=message):
        bundle(analytics, readiness, timeline, episodes)


def test_duplicate_names_within_a_team_cannot_be_referenced():
    analytics, readiness, timeline, episodes = detailed()
    twin = deepcopy(analytics["players"][0])
    analytics["players"].append(twin)
    for team in analytics["teams"]:
        for metric in public.BOX_METRICS + ("players",):
            team.pop(metric, None)
    with pytest.raises(public.PublicContractError, match="unique within a team"):
        public.build_public_report(analytics, readiness)


def test_detail_sections_under_contract_1_2_0_are_rejected_by_semantics_and_schema():
    report = bundle(*detailed())["public-report.json"]
    downgraded = {**report, "contract_version": "1.2.0"}
    with pytest.raises(public.PublicContractError, match="require contract_version 1.3.0"):
        public.validate_public_report_semantics(downgraded)
    with pytest.raises(public.PublicContractError, match="schema rejected"):
        public.validate_json_schemas({"public-report.json": downgraded}, SCHEMAS)


def _inject(path, value):
    report = deepcopy(bundle(*detailed())["public-report.json"])
    target = report
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return report


@pytest.mark.parametrize("path, value", [
    (("weapons", 0, "name"), "STEAM_0:0:42"),
    (("weapons", 0, "weapon"), "rating_score"),
    (("duels", 0, "killer_name"), "76561198000000000"),
    (("duels", 0, "victim_name"), "/home/x/"),
])
def test_privacy_guard_rejects_identifying_values_in_detail_sections(path, value):
    report = _inject(path, value)
    assert public.privacy_violations(report)
    with pytest.raises(public.PublicContractError):
        public.assert_public(report)
    with pytest.raises(public.PublicContractError):
        public.validate_public_report_semantics(report)


@pytest.mark.parametrize("path, value", [
    (("weapons", 0, "steam_id"), "x"),
    (("duels", 0, "killer_id"), 7),
    (("weapons", 0, "hit_groups", "position_samples"), 1),
])
def test_privacy_guard_and_schema_reject_identifying_keys_in_detail_sections(path, value):
    report = _inject(path, value)
    assert public.privacy_violations(report)
    with pytest.raises(public.PublicContractError, match="schema rejected"):
        public.validate_json_schemas({"public-report.json": report}, SCHEMAS)


def test_semantic_validator_catches_tampered_detail_rows():
    report = bundle(*detailed())["public-report.json"]
    for mutate in (
        lambda r: r["weapons"][0].update(raw_accuracy=0.9),
        lambda r: r["weapons"].reverse(),
        lambda r: r["weapons"].append(deepcopy(r["weapons"][0])),
        lambda r: r["duels"][0].update(cross_team=False),
        lambda r: r["duels"].append(deepcopy(r["duels"][0])),
        lambda r: r["duels"][0].update(killer_name="Ghost"),
    ):
        broken = deepcopy(report)
        mutate(broken)
        with pytest.raises(public.PublicContractError):
            public.validate_public_report_semantics(broken)


def test_bundle_rejects_mixed_contract_versions():
    documents = bundle(*detailed())
    timeline = {**documents["public-timeline.json"], "contract_version": "1.2.0"}
    with pytest.raises(public.PublicContractError, match="different contract versions"):
        public.validate_bundle_consistency(
            documents["public-report.json"], timeline, documents["momentum-episodes.json"],
        )


def test_unknown_contract_version_is_refused_before_schema_lookup():
    documents = bundle(*detailed())
    broken = {**documents["public-report.json"], "contract_version": "9.9.9"}
    with pytest.raises(public.PublicContractError, match="unsupported contract_version"):
        public.validate_json_schemas({"public-report.json": broken}, SCHEMAS)


def _strip_version(schema: dict) -> dict:
    return {
        key: (
            {**value, "contract_version": None} if key == "properties" else value
        )
        for key, value in schema.items() if key not in {"$id", "title"}
    }


@pytest.mark.parametrize("name", [
    "public-timeline-v1.schema.json", "momentumEpisode-v1.schema.json",
])
def test_1_3_0_timeline_and_momentum_schemas_differ_from_1_2_0_only_in_version(name):
    old = load(SCHEMAS / name)
    new = load(SCHEMAS / "1.3.0" / name)
    assert new["properties"]["contract_version"] == {"const": "1.3.0"}
    assert "/1.3.0/" in new["$id"]
    assert _strip_version(old) == _strip_version(new)


def test_1_3_0_report_schema_is_1_2_0_plus_the_two_optional_sections():
    old = load(SCHEMAS / "public-report-v1.schema.json")
    new = load(SCHEMAS / "1.3.0" / "public-report-v1.schema.json")
    assert new["required"] == old["required"]
    added = set(new["properties"]) - set(old["properties"])
    assert added == {"weapons", "duels"}
    for key in old["properties"]:
        if key != "contract_version":
            assert new["properties"][key] == old["properties"][key]
    for key, value in old["$defs"].items():
        assert new["$defs"][key] == value


def test_detail_bundle_matches_its_deterministic_goldens():
    documents = bundle(*detailed())
    for name, document in documents.items():
        assert document == load(PACKET / "fixtures" / "golden-1.3.0" / name)
    public.validate_bundle_consistency(
        documents["public-report.json"], documents["public-timeline.json"],
        documents["momentum-episodes.json"],
    )
