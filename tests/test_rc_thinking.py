"""Offline tests for an explicit 5-minute thought, including the real command and IP."""
from copy import deepcopy
import tkinter as tk

import pytest

from preview_thinking import ACTOR, build_preview, replay_world, scripted_reply
from src.choice_definitions import get_available_choices
from src.game_command import GameCommand
from src.rc_belief import get_subjective_history
from src.rc_interpretation import build_interpretation_input
from src.rc_thinking import think
from src.world_access import world_minutes
from test_witness_dialogue import game, hud, open_session, run, say


def idea(text="あの声は聞き覚えがある。", **extra):
    return dict({"proposition": text, "value": True, "confidence": 0.5, "status": "active",
                 "source_memory_ids": [], "source_revision_ids": [], "reason": "以前も聞いた気がする。"},
                **extra)


def reflect(world, *rows, actor=ACTOR):
    def advance(minutes):
        world["clock_min"] += minutes
    return think(world, actor, mock=lambda _: {"proposals": list(rows)},
                 advance=advance, is_current=lambda: True)


def target(world):
    (bid, item), = get_subjective_history(world, ACTOR).items()
    return dict(belief_id=bid, expected_revision_id=item["current_revision_id"])


def test_snapshot_then_simultaneous_publication():
    world = replay_world()
    data = build_interpretation_input(world, ACTOR)
    assert len(data["operations"]) == 1 and len(data["experiences"]) == 7
    assert not data["beliefs"]
    calls = []

    def mock(request):
        calls.append(request)
        assert set(request) == {"experiences", "operations", "beliefs", "instruction"}
        request["experiences"].clear()
        return scripted_reply(request)

    def advance(minutes):
        assert minutes == 5
        for _ in range(minutes):
            world["clock_min"] += 1
            assert not get_subjective_history(world, ACTOR)

    result = think(world, ACTOR, mock=mock, advance=advance, is_current=lambda: True)
    assert len(calls) == 1 and len(result.changes) == 2
    after = build_interpretation_input(world, ACTOR)
    assert after["experiences"] == data["experiences"]
    assert after["operations"] == data["operations"]
    first, second = [b["revisions"][0] for b in after["beliefs"].values()]
    assert first["at"] == second["at"] == 1613
    assert first["source_memory_ids"] == ["M3", "M4", "M5"]
    assert first["value"] is first["confidence"] is None
    assert second["value"] is True
    reflect(world, *scripted_reply(after)["proposals"])
    updated = build_interpretation_input(world, ACTOR)["beliefs"]
    rows = list(updated.values())[1]["revisions"]
    assert rows[0] == second and rows[1]["at"] == 1618
    assert rows[1]["source_revision_ids"] == [second["revision_id"]]


@pytest.mark.parametrize("count", [0, 1, 2, 5, 6])
def test_cardinality(count):
    world = {"clock_min": 0}
    result = reflect(world, *(idea(str(i)) for i in range(count)))
    if count <= 5:
        assert not result.reason and len(result.changes) == count and world["clock_min"] == 5
    else:
        assert result.reason and world == {"clock_min": 0}


@pytest.mark.parametrize("bad", [
    1, None, [], {"reason": "未定"}, idea(source_memory_ids=["M8"]),
    idea(source_memory_ids=["M1", "M1"]), idea(source_revision_ids=["Rnew"]),
    idea(source_revision_ids=[{}]), idea(value=1), idea(confidence=True),
    idea(confidence=float("nan")), idea(value=None), idea(status="withdrawn"),
    idea(belief_id="Bother", expected_revision_id="Rother"), idea(unknown=True),
])
def test_bad_second_rejects_whole_batch_without_cost(bad):
    world = replay_world()
    before = deepcopy(world)
    assert reflect(world, idea(), bad).reason == "invalid_proposals"
    assert world == before


def test_even_a_correct_guess_of_a_sibling_revision_is_rejected(monkeypatch):
    from types import SimpleNamespace
    import src.rc_belief as writer
    monkeypatch.setattr(writer, "uuid4", lambda: SimpleNamespace(hex="1" * 32))
    world = {"clock_min": 0}
    assert reflect(world, idea(), idea("別の案", source_revision_ids=["R" + "1" * 32])).reason
    assert world == {"clock_min": 0}


def test_deduplication_without_semantic_merging():
    world = {"clock_min": 0}
    result = reflect(world, idea(), idea(reason="別の理由"), idea(value=False), idea("似た声だ。"))
    assert result.maintained == 1 and len(result.changes) == 3
    assert reflect(world, idea()).maintained == 1
    assert len(get_subjective_history(world, ACTOR)) == 3 and world["clock_min"] == 10


def test_target_once_and_actor_scoping():
    world = replay_world()
    reflect(world, idea())
    pointer = target(world)
    before = deepcopy(world)
    assert reflect(world, idea(**pointer), idea(confidence=0.9, **pointer)).reason
    assert reflect(world, idea(**pointer), actor="愉快犯").reason
    assert reflect(world, idea(source_memory_ids=["M1"]), actor="愉快犯").reason
    assert reflect(world, idea(source_revision_ids=[pointer["expected_revision_id"]]), actor="愉快犯").reason
    assert world == before


def test_revise_hold_withdraw_revive_and_maintain():
    world = {"clock_min": 0}
    reflect(world, idea())
    old = target(world)
    for value, score, status in [(True, 0.9, "active"), (True, 0.3, "active"),
                                 (None, None, "active"), (None, None, "withdrawn"),
                                 (False, 0.7, "active")]:
        pointer = target(world)
        result = reflect(world, idea(value=value, confidence=score, status=status, **pointer,
                                     source_revision_ids=[pointer["expected_revision_id"]]))
        assert result.changes[0]["outcome"] == "updated"
    assert reflect(world, idea(**old)).reason
    assert reflect(world, idea(value=False, confidence=0.7, **target(world))).maintained == 1
    assert world_minutes(world) == 35
    rows = get_subjective_history(world, ACTOR)[old["belief_id"]]["revisions"]
    assert [r["at"] for r in rows] == [5, 10, 15, 20, 25, 30]
    assert rows[-2]["status"] == "withdrawn"


@pytest.mark.parametrize("reply", [None, [], {"proposals": {}}, {"proposals": [], "approve": True}])
def test_malformed_envelope(reply):
    world = {"clock_min": 0}
    result = think(world, ACTOR, mock=lambda _: reply, advance=pytest.fail, is_current=lambda: True)
    assert result.reason == "invalid_proposals" and world == {"clock_min": 0}


def test_changed_world_exception_and_clock():
    world = replay_world()

    def fail(request):
        raise RuntimeError("offline")

    def call(mock):
        return think(world, ACTOR, mock=mock, advance=lambda _: None, is_current=lambda: True)

    assert call(fail).reason == "mock_failed"
    assert call(scripted_reply).reason == "stale_thought"
    assert not get_subjective_history(world, ACTOR)
    assert world["clock_min"] == 1608

    def conflict(data):
        reflect(world, idea("先に確定した認識"))
        return scripted_reply(data)

    assert call(conflict).reason == "stale_thought"
    assert len(get_subjective_history(world, ACTOR)) == 1 and world["clock_min"] == 1613


@pytest.mark.parametrize("action,elapsed", [("observe", 3), ("wait", 5), (None, 0)])
def test_shared_game_time_and_ip(game, monkeypatch, action, elapsed):
    import src.rc_ai as ai
    world = game.director_world
    world["clock_min"] = 1438
    game.pipeline.think_mock = lambda _: {"proposals": [idea(), idea("もう一つ")]}
    observed = []

    def choose(actor, state, choices):
        assert actor.name == "愉快犯" and {c.action_key for c in choices} <= {"observe", "wait"}
        return next((c for c in choices if c.action_key == action), None)

    def log(**kwargs):
        assert not get_subjective_history(world, ACTOR)
        observed.append((kwargs["actor_id"], kwargs["action_id"], world_minutes(world)))

    monkeypatch.setattr(ai, "select_action", choose)
    monkeypatch.setattr(game.pipeline, "_record_action_log", log)
    result = game.command_service.execute(GameCommand("think", ACTOR, source="HUD"))
    assert result.action_outcome.executed and len(result.belief_updates) == 2
    assert not result.stage_failures and not result.operation_transitions
    assert observed == ([("愉快犯", action, 1438 + elapsed)] if action else [])
    assert world_minutes(world) == 1443
    actor, history = hud(game).read_beliefs()
    assert actor == ACTOR and len(history) == 2
    assert all(b["revisions"][-1]["at"] == 1443 for b in history.values())


def test_no_implicit_call_or_override(game):
    state = game.game_state
    assert not run(game, "think").executed
    for actor in state["party"].values():
        assert all(c.action_key != "think" for c in get_available_choices(actor, state))
    game.pipeline.think_mock = pytest.fail
    assert not run(game, "think", "承認").executed
    assert not run(game, "think", actor="愉快犯").executed
    assert not run(game, "think", actor="不明").executed
    cmd = GameCommand("think", ACTOR, time_min_override=0)
    assert not game.command_service.execute(cmd).action_outcome.executed
    open_session(game)
    before = world_minutes(game.director_world)
    say(game, "メール")
    assert not run(game, "think").executed
    say(game, "/end")
    assert world_minutes(game.director_world) == before


def test_same_rule_for_ai(game):
    world = game.director_world
    start = world_minutes(world)
    game.game_state.update(input_pending=True, _rc_minutes_advanced_while_pending=2)
    game.pipeline.think_mock = lambda _: {"proposals": [idea()]}
    assert run(game, "think", actor="愉快犯", source="RC_AI").executed
    assert not get_subjective_history(world, ACTOR)
    assert len(get_subjective_history(world, "愉快犯")) == 1
    assert world_minutes(world) == start + 5
    assert game.game_state["_rc_minutes_advanced_while_pending"] == 7


def test_dialogue_to_save_reload(game):
    open_session(game)
    say(game, "メール")
    say(game, "/end")
    game.pipeline.think_mock = lambda _: {"proposals": [idea(source_memory_ids=["M2"])]}
    assert run(game, "think").executed
    callbacks = hud(game)
    snapshot = callbacks.read_beliefs()
    assert len(snapshot[1]) == 1
    callbacks.on_save()
    game.pipeline.think_mock = pytest.fail
    callbacks.on_load()
    assert callbacks.read_beliefs() == snapshot


def test_preview_history_button_and_no_change(monkeypatch):
    monkeypatch.setenv("HUD_INTELLIGENCE_PANEL", "1")
    try:
        panel, button = build_preview()
    except tk.TclError as error:
        if "display" in str(error):
            pytest.skip(str(error))
        raise
    try:
        panel.root.update()
        assert panel.belief_button.winfo_ismapped()
        assert not panel.read_beliefs()[1]
        button.invoke()
        panel.belief_button.invoke()
        assert "確信度 0.80" in panel.belief_text.get("1.0", "end")
        button.invoke()
        assert panel.belief_text.get("1.0", "end").count("判断保留") == 2
        assert "#3 " in panel.belief_details.get("1.0", "end")
        before = panel.read_beliefs()
        button.invoke()
        assert panel.read_beliefs() == before
    finally:
        panel.destroy()


def test_confidence_change_needs_existing_version():
    world = {"clock_min": 0}
    reflect(world, idea())
    original = deepcopy(world)
    assert reflect(world, idea(confidence=0.6)).reason == "invalid_proposals"
    assert world == original
    assert reflect(world, idea(confidence=0.6, **target(world))).changes[0]["outcome"] == "updated"


def test_structured_clock_rollover(game):
    world = game.director_world
    world.update(clock_min=1438, clock={"day": 1, "hour": 23, "minute": 58})
    game.pipeline.think_mock = lambda _: {"proposals": []}
    assert run(game, "think").executed
    assert world["clock"] == {"day": 2, "hour": 0, "minute": 3}
    assert world["t_min"] == world["clock_min"] == 1443


def test_replacement_during_mock_never_publishes(game):
    state = game.game_state
    old = game.director_world
    replacement = deepcopy(old)

    def replace(request):
        state.update(world=replacement, director_world=replacement)
        return {"proposals": [idea()]}

    game.pipeline.think_mock = replace
    assert run(game, "think").reason == "stale_thought"
    assert old == replacement and not get_subjective_history(old, ACTOR)


def test_other_actor_changes_survive_completion():
    world = {"clock_min": 0}

    def advance(minutes):
        from src.rc_belief import BeliefChange, apply_subjective_belief
        world["clock_min"] += minutes
        apply_subjective_belief(world, BeliefChange("愉快犯", "別の認識", True, 0.7, "別の経験"))

    result = think(world, ACTOR, mock=lambda _: {"proposals": [idea()]},
                   advance=advance, is_current=lambda: True)
    assert result.changes
    assert set(world["actor_beliefs"]) == {ACTOR, "愉快犯"}
