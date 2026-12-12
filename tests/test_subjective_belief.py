"""Offline tests of actor-owned judgments. No interpretation or real Job data."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import math
import tkinter as tk

import pytest
import yaml

from src.rc_belief import (
    BeliefChange, apply_subjective_belief, get_actor_beliefs, get_subjective_history,
    project_pending_rc_beliefs, update_actor_belief,
)
from src.rc_context import build_rc_context_bundle
from src.rc_memory import get_actor_memory_sources
from src.ui.director_hud import DirectorHUD
from preview_beliefs import build_preview
from test_witness_dialogue import game, hud, open_session, say


COP = "刑事"
OTHER = "愉快犯"


def proposal(last=None, **changes):
    args = dict(actor_id=COP, proposition="私は焦っている", value=True,
                confidence=0.4, reason="返事を待てなかった")
    if last:
        args.update(belief_id=last["belief_id"], expected_revision_id=last["revision_id"])
    return BeliefChange(**{**args, **changes})


def submit(world, last=None, **changes):
    result = apply_subjective_belief(world, proposal(last, **changes))
    assert result is not None
    return result


def heard(game):
    open_session(game)
    say(game, "天気")
    say(game, "メール")
    say(game, "/end")
    return [m["memory_id"] for m, reply in get_actor_memory_sources(game.director_world, COP) if reply]


def test_subjective_lifecycle_and_independent_beliefs():
    world = {"clock_min": 432}
    initial = proposal()
    first = apply_subjective_belief(world, initial)
    assert first["outcome"] == "created"
    assert apply_subjective_belief(world, initial) is None
    bid = first["belief_id"]
    original = get_subjective_history(world, COP)[bid]["revisions"][0]
    world["clock_min"] = 625
    second = submit(world, first, confidence=0.7, reason="改めて思い返した")
    before = deepcopy(world)
    maintained = submit(world, second, confidence=0.7, reason="別の理由",
                        source_revision_ids=(first["revision_id"],))
    assert maintained == dict(second, outcome="maintained")
    assert apply_subjective_belief(world, proposal(first, confidence=0.7)) is None
    assert world == before
    third = submit(world, second, confidence=0.1)
    fourth = submit(world, third, value=False, confidence=0.8)
    assert get_actor_beliefs(world, COP)[bid]["value"] is False
    fifth = submit(world, fourth, proposition="自分は慎重すぎる", confidence=1)
    hold = submit(world, fifth, value=None, confidence=None)
    assert get_actor_beliefs(world, COP)[bid]["value"] is None
    withdrawn = submit(world, hold, value=None, confidence=None, status="withdrawn")
    assert not get_actor_beliefs(world, COP)
    revived = submit(world, withdrawn, confidence=0)
    opposite = submit(world, value=False)
    current = get_actor_beliefs(world, COP)
    assert current[bid]["value"] is True and current[opposite["belief_id"]]["value"] is False
    assert current[bid]["revision_id"] == revived["revision_id"]
    assert "revisions" not in current[bid]
    history = get_subjective_history(world, COP)[bid]
    rows = history["revisions"]
    assert rows[0] == original and rows[0]["at"] == 432
    assert rows[1]["reason"] == "改めて思い返した" and rows[1]["at"] == 625
    assert len({r["revision_id"] for r in rows}) == len(rows) == 8
    assert rows[-2]["status"] == "withdrawn" and rows[-1]["status"] == "active"
    rows.clear()
    current[bid]["value"] = False
    assert len(get_subjective_history(world, COP)[bid]["revisions"]) == 8
    assert get_actor_beliefs(world, COP)[bid]["value"] is True


@pytest.mark.parametrize("bad", [
    {"actor_id": ""}, {"proposition": " "}, {"reason": None}, {"value": 1}, {"value": "true"},
    {"value": None}, {"confidence": None}, {"confidence": True}, {"confidence": "0.5"},
    {"confidence": -0.1}, {"confidence": 1.01}, {"confidence": math.nan}, {"confidence": math.inf},
    {"status": "other"}, {"source_memory_ids": "bad"}, {"source_memory_ids": (None,)},
    {"source_memory_ids": ("absent",)}, {"source_revision_ids": ("absent",)},
    {"source_revision_ids": ([],)}, {"expected_revision_id": "stale"}, {"actor_id": OTHER},
    {"belief_id": "first_inquiry_target_selected"},
])
def test_invalid_update_is_atomic(bad):
    world = {}
    first = submit(world)
    before = deepcopy(world)
    assert apply_subjective_belief(world, proposal(first, **bad)) is None
    assert world == before


def test_only_one_concurrent_update_can_win():
    world = {}
    first = submit(world)
    requests = [proposal(first, confidence=c) for c in (0.3, 0.9)]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda c: apply_subjective_belief(world, c), requests))
    assert sum(r is not None for r in results) == 1
    assert len(get_subjective_history(world, COP)[first["belief_id"]]["revisions"]) == 2


def test_sources_operation_boundary_and_context(game):
    mids = heard(game)
    assert len(mids) == 2
    world = game.director_world
    before = deepcopy(world)
    op, = get_actor_beliefs(world, COP).values()
    first = submit(world, source_memory_ids=mids)
    bid = first["belief_id"]
    other = submit(world, actor_id=OTHER)
    revised = submit(world, first, confidence=0.77, source_revision_ids=[first["revision_id"]])
    held = submit(world, value=None, confidence=None,
                  source_revision_ids=[first["revision_id"], revised["revision_id"]])
    assert get_actor_beliefs(world, COP)[op["belief_id"]] == op
    assert project_pending_rc_beliefs(world) == []
    assert {**world, "actor_beliefs": before["actor_beliefs"]} == before
    frozen = deepcopy(world)
    for change in [
        proposal(actor_id=OTHER, source_memory_ids=mids), proposal(source_memory_ids=mids * 2),
        proposal(source_revision_ids=[other["revision_id"]]),
        proposal(belief_id=op["belief_id"], expected_revision_id=first["revision_id"]),
        proposal(revised, source_memory_ids=["unknown"]),
    ]:
        assert apply_subjective_belief(world, change) is None
    assert update_actor_belief(world, get_actor_beliefs(world, COP)[bid]) is None
    assert update_actor_belief(world, dict(op, belief_id=bid)) is None
    assert world == frozen
    assert apply_subjective_belief({}, proposal(source_memory_ids=mids)) is None
    assert apply_subjective_belief({}, proposal(source_revision_ids=[first["revision_id"]])) is None
    history = get_subjective_history(world, COP)
    replies = {m["memory_id"]: r for m, r in get_actor_memory_sources(world, COP)}
    ids = history[bid]["revisions"][0]["source_memory_ids"]
    assert [replies[mid] for mid in ids] == world["dialogue_history"][0]["utterances"][1::2]
    beliefs = build_rc_context_bundle(COP, game.game_state, game.director)["beliefs"]
    assert type(beliefs[bid]["confidence"]) is float and beliefs[bid]["confidence"] == 0.77
    assert beliefs[held["belief_id"]]["confidence"] is beliefs[held["belief_id"]]["value"] is None
    assert "revisions" not in beliefs[bid] and other["belief_id"] not in beliefs
    submit(world, revised, status="withdrawn")
    assert bid not in build_rc_context_bundle(COP, game.game_state, game.director)["beliefs"]


@pytest.mark.parametrize("damage", ["cycle", "self", "forward", "pointer", "duplicate", "actor",
                                    "memory", "missing", "order", "status", "confidence"])
def test_corrupt_graph_is_not_exposed_or_silently_repaired(game, damage):
    mids = heard(game)
    world = game.director_world
    a = submit(world, source_memory_ids=mids)
    b = submit(world, a, confidence=0.6, source_revision_ids=(a["revision_id"],))
    item = world["actor_beliefs"][COP][a["belief_id"]]
    first, second = item["revisions"]
    if damage in ("cycle", "forward"):
        first["source_revision_ids"] = [b["revision_id"]]
        if damage == "forward":
            second["source_revision_ids"] = []
    elif damage == "self":
        second["source_revision_ids"] = [b["revision_id"]]
    elif damage == "pointer":
        item["current_revision_id"] = a["revision_id"]
    elif damage == "duplicate":
        first["revision_id"] = second["revision_id"]
    elif damage == "actor":
        item["actor_id"] = OTHER
    elif damage == "memory":
        world["dialogue_history"] = []
    elif damage == "missing":
        del first["value"]
    elif damage == "order":
        first["sequence"] = second["sequence"]
    elif damage == "status":
        first["status"] = "lost"
    elif damage == "confidence":
        second["confidence"] = False
    before = deepcopy(world)
    assert list(get_actor_beliefs(world, COP)) == ["first_inquiry_target_selected"]
    assert get_subjective_history(world, COP) == {}
    assert apply_subjective_belief(world, proposal(b)) is None
    assert world == before


def test_save_load_history_and_legacy_world(game, tmp_path):
    callbacks = hud(game)
    mids = heard(game)
    callbacks.on_save()
    callbacks.on_load()
    world = game.director_world
    assert not get_subjective_history(world, COP)
    a = submit(world, source_memory_ids=mids, proposition="時刻は 21:12 #未確認")
    b = submit(world, a, value=None, confidence=None, source_revision_ids=[a["revision_id"]])
    c = submit(world, b, status="withdrawn", reason='「確認」より "保留"')
    for last in [c, None]:
        if last is None:
            submit(game.director_world, c, confidence=0.65)
        snapshot = deepcopy(game.director_world)
        callbacks.on_save()
        path = tmp_path / "director_world.yml"
        raw = path.read_bytes()
        assert yaml.safe_load(raw.decode())["actor_beliefs"] == snapshot["actor_beliefs"]
        for _ in range(2):
            callbacks.on_load()
            loaded = game.director_world
            assert loaded["actor_beliefs"] == snapshot["actor_beliefs"]
            assert loaded["clock_min"] == snapshot["clock_min"]
            assert path.read_bytes() == raw
            rows = get_subjective_history(loaded, COP)[a["belief_id"]]["revisions"]
            assert len(rows) == (3 if last else 4)
            assert rows[1]["value"] is rows[1]["confidence"] is None
            assert (a["belief_id"] in get_actor_beliefs(loaded, COP)) == (last is None)
    path.write_text("clock_min: 42\n", encoding="utf-8")
    callbacks.on_load()
    assert not get_subjective_history(game.director_world, COP)


@pytest.mark.parametrize("mode", ["normal", "debug", "demo"])
def test_intelligence_panel_follows_actor_and_loaded_world(game, tmp_path, monkeypatch, mode):
    monkeypatch.setenv("HUD_INTELLIGENCE_PANEL", "1")
    monkeypatch.setenv("HUD_DEBUG", str(int(mode == "debug")))
    monkeypatch.setenv("HUD_DEMO", str(int(mode == "demo")))
    mids = heard(game)
    world = game.director_world
    try:
        panel = DirectorHUD("Belief test")
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    game.director_hud = panel
    callbacks = hud(game)
    path = tmp_path / "director_world.yml"

    def current():
        panel.pump()
        return panel.belief_text.get("1.0", "end-1c")

    def details():
        return panel.belief_details.get("1.0", "end-1c")

    try:
        callbacks.bind_to_hud()
        assert "有効な認識なし" in current()
        a = submit(world, source_memory_ids=mids)
        assert "肯定 / 確信度 0.40" in current()
        b = submit(world, a, value=False, confidence=0.8, proposition="急ぐべきだ",
                   source_revision_ids=[a["revision_id"]], reason="時間がある")
        assert "否定 / 確信度 0.80" in current() and "焦っている" not in current()
        assert panel.belief_text.winfo_ismapped() and panel.belief_button.winfo_ismapped()
        assert panel.external_heading_label.winfo_ismapped()
        before = deepcopy(world)
        panel.belief_button.invoke()
        panel.pump()
        assert str(panel.belief_details["state"]) == str(panel.belief_text["state"]) == "disabled"
        for text in [a["belief_id"], a["revision_id"], b["revision_id"], *mids, "時間がある",
                     "0.40", "0.80", "焦っている", "急ぐべきだ", "世界時刻"]:
            assert text in details()
        assert world == before and not path.exists()
        hold = submit(world, b, value=None, confidence=None)
        assert "判断保留" in current() and "確信度" not in current()
        withdrawn = submit(world, hold, status="withdrawn")
        assert "有効な認識なし" in current() and "撤回" in details()
        revived = submit(world, withdrawn, confidence=0.65)
        assert "0.65" in current()
        callbacks.on_save()
        submit(world, revived, confidence=0.9)
        assert "0.90" in current()
        callbacks.on_load()
        assert "0.65" in current() and "0.90" not in details()
        assert revived["revision_id"] in details()
        submit(game.director_world, actor_id=OTHER, proposition="別の視点")
        game.game_state["active_char"] = game.game_state["party"][OTHER]
        assert "別の視点" in current() and "焦っている" not in current()
        assert "別の視点" in details() and a["revision_id"] not in details()
        panel._belief_window.destroy()
        panel.belief_button.invoke()
        assert "別の視点" in details()
    finally:
        panel.destroy()


def test_isolated_walkthrough(tmp_path, monkeypatch):
    monkeypatch.setenv("HUD_INTELLIGENCE_PANEL", "1")
    monkeypatch.setenv("HUD_DEBUG", "0")
    monkeypatch.setenv("HUD_DEMO", "0")
    try:
        panel, button = build_preview(tmp_path)
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    try:
        panel.pump()
        panel.belief_button.invoke()
        for expected, count in [("0.40", 1), ("0.70", 2), ("0.70", 2), ("判断保留", 3),
                                ("有効な認識なし", 4), ("否定", 5), ("否定", 5),
                                ("有効な認識なし", 0), ("否定", 5)]:
            if count != 1:
                button.invoke()
            panel.pump()
            assert expected in panel.belief_text.get("1.0", "end-1c")
            assert panel.belief_details.get("1.0", "end-1c").count("世界時刻") == count
        assert button.cget("text") == "確認終了"
        assert list(tmp_path.iterdir()) == [tmp_path / "director_world.yml"]
    finally:
        panel.destroy()
