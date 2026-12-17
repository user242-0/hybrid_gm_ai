"""Offline boundary tests. All actions, utterances and proposals here are fixtures."""
from copy import deepcopy
import json

import pytest
import yaml

from preview_interpretation import (
    ACTOR, DETOUR, DIRECT, DIRECTION, alternate_reflection, inspect_world, scripted_reflection, stage, walkthrough,
)
from src.rc_belief import BeliefChange, apply_subjective_belief, get_subjective_history
from src.rc_interpretation import (
    build_interpretation_input, build_performance_input, interpret_once,
)
from src.rc_memory import get_actor_memory_ids
from test_witness_dialogue import game, open_session, say


COP = "刑事"


def encoded(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False)


def test_same_evidence_different_traits_and_controller():
    world = {"controller_id": "human", "actor_traits": DIRECTION, "truth": "SECRET"}
    stage(world, DIRECTION)
    source = deepcopy(world)
    first = build_performance_input(world, ACTOR, traits_by_actor=DIRECTION)
    assert first["traits"] == list(DIRECTION[ACTOR])
    assert not build_performance_input(world, COP, traits_by_actor=DIRECTION)["traits"]
    before = encoded(build_interpretation_input(world, ACTOR))
    first["traits"].clear()
    first["experiences"]["M1"]["summary"] = "SECRET"
    assert world == source
    world.update(controller_id="AI", actor_traits={}, truth="DIFFERENT")
    assert not build_performance_input(world, ACTOR)["traits"]
    assert encoded(build_interpretation_input(world, ACTOR)) == before
    assert DETOUR in before
    for text in ("SECRET", "human", "traits", ACTOR, *DIRECTION[ACTOR]):
        assert text not in before


def test_only_performed_events_cross_boundary_and_new_belief_returns_to_actor():
    left, right = {}, {}
    assert stage(left, {}) == DIRECT
    assert stage(right, DIRECTION) == DETOUR
    assert not build_interpretation_input(right, ACTOR)["beliefs"]
    original = deepcopy(left)
    assert interpret_once(left, ACTOR, mock=scripted_reflection)["outcome"] == "unchanged"
    assert left == original
    result = interpret_once(right, ACTOR, mock=scripted_reflection)
    assert result["outcome"] == "created"
    bid = result["belief_id"]
    payload = build_performance_input(right, ACTOR, traits_by_actor=DIRECTION)
    assert payload["beliefs"][bid]["revisions"][0]["source_memory_ids"] == ["M1"]
    assert get_subjective_history(right, ACTOR)[bid]["revisions"][0]["source_memory_ids"] == (
        get_actor_memory_ids(right, ACTOR))
    assert build_interpretation_input(right, COP) == build_interpretation_input({}, COP)


def test_six_pairs_through_actual_dialogue_preserve_questions_and_repetitions(game):
    session = open_session(game)
    questions = ["少し休みますか？", "天気", "メール", "メール", "何時でしたか？", "ありがとう"]
    for q in questions:
        say(game, q)
    say(game, "/end")
    world = game.director_world
    rows = session["utterances"]
    assert len(rows) == 12
    for row in rows:
        row.update(testimony_id="HIDDEN", request_id="HIDDEN", rationale="HIDDEN")
    apply_subjective_belief(world, BeliefChange(ACTOR, "HIDDEN", True, 1, "HIDDEN"))
    before = deepcopy(world)
    data = build_interpretation_input(world, COP)
    assert world == before
    assert data["operations"] and not data["beliefs"]
    assert "HIDDEN" not in encoded(data)
    assert "あなたは刑事" not in encoded(data)
    pairs = [(k, v) for k, v in data["experiences"].items() if "heard" in v]
    assert [v["said"] for k, v in pairs] == questions
    assert [v["heard"] for k, v in pairs] == [r["text"] for r in rows[1::2]]
    assert len(get_actor_memory_ids(world, COP)) == 7
    assert not build_interpretation_input(world, ACTOR)["experiences"]
    assert build_interpretation_input(yaml.safe_load(yaml.safe_dump(world)), COP) == data
    handle = pairs[0][0]
    result = interpret_once(world, COP, mock=lambda _: {
        "proposition": "私は休憩を提案した", "reason": "自分の質問を振り返った",
        "value": True, "confidence": 1, "status": "active",
        "source_memory_ids": [handle], "source_revision_ids": [],
    })
    assert result["outcome"] == "created"
    original = get_subjective_history(world, COP)[result["belief_id"]]["revisions"][0]
    assert original["source_memory_ids"][0].endswith(rows[1]["utterance_id"])


@pytest.mark.parametrize("broken", ["speaker", "time", "duplicate", "missing", "unrecorded"])
def test_invalid_or_unexperienced_pairs_are_not_visible(game, broken):
    session = open_session(game)
    say(game, "漏れてはいけない質問")
    rows = session["utterances"]
    if broken == "speaker":
        rows[0]["speaker_id"] = ACTOR
    elif broken == "time":
        rows[1]["at"] += 1
    elif broken == "duplicate":
        rows.append(deepcopy(rows[0]))
    elif broken == "missing":
        rows.pop()
    else:
        game.director_world["actor_memories"][COP].pop()
    data = build_interpretation_input(game.director_world, COP)
    assert all("heard" not in item for item in data["experiences"].values())
    assert "漏れてはいけない質問" not in encoded(data)


def test_revision_history_and_nonpersistent_maintenance_reason():
    world = {}
    stage(world, DIRECTION)
    first = interpret_once(world, ACTOR, mock=scripted_reflection)
    bid = first["belief_id"]

    def revise(**values):
        def mock(data):
            prev = data["beliefs"][bid]["current_revision_id"]
            return dict(scripted_reflection(data), belief_id=bid, expected_revision_id=prev,
                        source_revision_ids=[prev], **values)
        return interpret_once(world, ACTOR, mock=mock)

    before = deepcopy(world)
    result = revise(reason="もう少し考えたい")
    assert result["outcome"] == "maintained" and result["reason"] == "もう少し考えたい"
    assert world == before
    assert revise(value=None, confidence=None, reason="保留")["outcome"] == "updated"
    assert revise(value=None, confidence=None, status="withdrawn", reason="撤回")["outcome"] == "updated"
    world = yaml.safe_load(yaml.safe_dump(world, allow_unicode=True))
    history = build_interpretation_input(world, ACTOR)["beliefs"][bid]
    assert [r["reason"] for r in history["revisions"]][1:] == ["保留", "撤回"]
    assert history["revisions"][1]["value"] is None
    assert history["revisions"][2]["status"] == "withdrawn"
    assert history["revisions"][1]["source_revision_ids"] == [first["revision_id"]]
    assert revise(value=False, reason="改めて否定")["outcome"] == "updated"
    assert len(get_subjective_history(world, ACTOR)[bid]["revisions"]) == 4


@pytest.mark.parametrize("bad", [
    {"actor_id": COP}, {"traits": []}, {"_formation_id": "B1"},
    {"confidence": float("nan")}, {"value": 1}, {"belief_id": "B1"},
    {"source_memory_ids": ["M2"]}, {"source_memory_ids": ["M1", "M1"]},
    {"source_memory_ids": [None]}, {"source_revision_ids": ["foreign"]},
    {"status": "withdrawn"}, {"expected_revision_id": None, "belief_id": None},
])
def test_invalid_response_cannot_create_or_reassign_beliefs(bad):
    world = {}
    stage(world, DIRECTION)
    before = deepcopy(world)
    result = interpret_once(world, ACTOR, mock=lambda data: dict(scripted_reflection(data), **bad))
    assert result["outcome"] == "rejected"
    assert world == before


def test_actor_update_during_request_rejects_stale_result():
    world = {}
    stage(world, DIRECTION)

    def mock(data):
        assert data == build_interpretation_input(world, ACTOR)
        apply_subjective_belief(world, BeliefChange(ACTOR, "別の認識", True, 1, "先に確定"))
        return scripted_reflection(data)

    assert interpret_once(world, ACTOR, mock=mock)["outcome"] == "stale"
    assert len(get_subjective_history(world, ACTOR)) == 1


def test_read_only_preview_and_no_default_transcript(tmp_path, capsys):
    walkthrough()
    assert "自己解釈入力 一致" in capsys.readouterr().out
    world = {}
    stage(world, DIRECTION)
    path = tmp_path / "director_world.yml"
    path.write_text(yaml.safe_dump(world, allow_unicode=True), encoding="utf-8")
    original = path.read_bytes()
    inspect_world(path, ACTOR, False)
    assert DETOUR not in capsys.readouterr().out
    inspect_world(path, ACTOR, True)
    assert DETOUR in capsys.readouterr().out
    assert path.read_bytes() == original


def test_same_input_can_yield_different_or_no_self_knowledge():
    seed = {}
    stage(seed, DIRECTION)
    expected = build_interpretation_input(seed, ACTOR)
    observed = []
    for model in (scripted_reflection, alternate_reflection, lambda _: {"reason": "まだ分からない"}):
        world = deepcopy(seed)
        assert build_interpretation_input(world, ACTOR) == expected
        result = interpret_once(world, ACTOR, mock=model)
        if result["outcome"] == "unchanged":
            assert world == seed
        else:
            bid = result["belief_id"]
            observed.append(get_subjective_history(world, ACTOR)[bid]["revisions"][0]["proposition"])
    assert len(set(observed)) == 2


def test_duplicate_memory_rejected_before_interpreter_runs():
    world = {}
    stage(world, DIRECTION)
    bucket = world["actor_memories"][ACTOR]
    bucket.append(deepcopy(bucket[0]))
    with pytest.raises(ValueError, match="Ambiguous"):
        interpret_once(world, ACTOR, mock=lambda _: pytest.fail("ambiguous input"))
