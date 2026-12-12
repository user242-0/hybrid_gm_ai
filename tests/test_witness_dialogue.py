from copy import deepcopy
import threading
import time
from queue import Queue

import pytest

from test_gui_dialogue import console, tk_root  # shared real Tk widgets and queues

import src.simulation as sim
from src import dialogue_service as dialogue
from src.action_definitions import get_action_spec, get_action_specs
from src.actor_view_state import inject_actor_discovery
from src.choice_definitions import get_available_choices
from src.director.director import Director, load_yaml
from src.director.registry import extract_goals_from_pack, load_pack
from src.game_command import GameCommand
from src.game_command_service import GameCommandService
from src.game_context import GameContext
from src.init_state import init_game_state
from src.operation_reader import get_active_operation
from src.rc_context import build_rc_context_bundle
from src.rc_memory import (
    get_actor_memory_sources, get_recent_actor_memories, project_dialogue_to_rc_memory,
    project_pending_rc_memories, record_actor_memory,
)
from src.scheduler import Scheduler
from src.ui.action_pipeline import ActionPipeline
from src.ui.hud_callbacks import HUDCallbacks
from src.world_defaults import apply_world_defaults


@pytest.fixture
def game(monkeypatch, tmp_path):
    pack = load_pack("cop_trickster")
    get_action_specs(pack)
    director = Director(premise=load_yaml("data/director/premise.yml")["premise"],
                        goals_dict=extract_goals_from_pack(pack))
    state = init_game_state()
    world = apply_world_defaults(director.synthesize_world(), pack)
    state.update(world=world, director_world=world)
    sim.ensure_clock(world)
    ctx = GameContext(Scheduler(), state, {}, director=director, director_world=world)
    ctx.pipeline = ActionPipeline(state, director)
    # Keep the gameplay and Director lifecycle; isolate the job's disk logs.
    monkeypatch.setattr(ctx.pipeline, "_record_action_log", lambda **kwargs: None)
    monkeypatch.setattr(ctx.pipeline, "_emit_scene_graph", lambda *args, **kwargs: None)
    ctx.command_service = GameCommandService(state, ctx.pipeline, director)
    monkeypatch.setattr(sim, "ctx", ctx)
    monkeypatch.setattr(sim, "USE_CLI", False)
    monkeypatch.setattr(sim, "_director_world_path", lambda: tmp_path / "director_world.yml")
    monkeypatch.setattr(dialogue, "log_q", Queue())
    director.set_actor_mode(world, "刑事", "WITNESS")
    inject_actor_discovery(world, "刑事", "camera_skew_noticed")
    assert run(ctx, "start_inquiry_operation", source="HUD").executed
    return ctx


def run(ctx, action, *args, actor="刑事", source="GUI"):
    return ctx.command_service.execute(GameCommand(action, actor, args, source)).action_outcome


def choose(ctx):
    assert run(ctx, "choose_first_inquiry_target", source="HUD").executed


def open_session(ctx):
    choose(ctx)
    state = ctx.game_state
    choice, = [c for c in get_available_choices(state["active_char"], state)
               if c.action_key == dialogue.START_ACTION]
    assert choice.params == {"witness_id": "witness_a"}
    event = dialogue.ConsoleInput("1", state.get("dialogue_input_scope"), None, choice)
    sim.dispatch_console_input(state, state["active_char"], event, {})
    return dialogue.active(state)


def say(ctx, text, sid=None):
    state = ctx.game_state
    if sid is None:
        sid = dialogue.active(state)["session_id"]
    event = dialogue.ConsoleInput(text, sid, sid)
    sim.dispatch_console_input(state, state["active_char"], event, {})


def hud(ctx):
    return HUDCallbacks(ctx, get_action_spec=get_action_spec, pick_action=sim.pick_action,
                        dispatch_action=sim.dispatch_action, ui_show_micro=lambda *args: None,
                        director_clock_string=sim._director_clock_string, ensure_clock=sim.ensure_clock,
                        save_director_world=sim.save_director_world, load_director_world=sim.load_director_world,
                        request_auto_step=ctx.request_auto_step)


@pytest.mark.parametrize("invalid", ["phase", "target", "actor", "location", "legacy_location", "auto"])
def test_contact_rejection_has_no_world_effects(game, invalid):
    state, world = game.game_state, game.director_world
    if invalid != "phase":
        choose(game)
    actor = "愉快犯" if invalid == "actor" else "刑事"
    if invalid == "location":
        world["actor_locations"]["刑事"] = "酒場"
    if invalid == "legacy_location":
        del world["actor_locations"]["刑事"]
        state["current_location"] = "警察署_控室"
    before = deepcopy(world)
    result = run(game, dialogue.START_ACTION, "愉快犯" if invalid == "target" else "witness_a",
                 actor=actor, source="RC_AI" if invalid == "auto" else "GUI")
    assert not result.executed and not result.effects_committed
    assert not dialogue.active(state) and world == before
    if invalid in ("phase", "location", "legacy_location"):
        assert dialogue.START_ACTION not in [c.action_key for c in get_available_choices(state["active_char"], state)]


def test_exchange_identity_repeated_testimony_and_return_to_actions(game):
    state, world = game.game_state, game.director_world
    session = open_session(game)
    assert session["location"] == "警察署_控室"
    assert session["operation_id"] == get_active_operation(world, "刑事")["id"]
    assert "witness_a" not in state["party"] and state["current_target"] == "愉快犯"
    before = deepcopy(world)
    for text in ("こんにちは", "  当日  の状況は？  ", "物音は？", "何時？", "メール", "1", "送信履歴", "ありがとう", "劇場の管理者は？"):
        say(game, text)
    rows = session["utterances"]
    assert len(rows) == 18 and len({r["utterance_id"] for r in rows}) == 18
    assert [r["order"] for r in rows] == list(range(1, 19))
    assert rows[2]["text"] == "  当日  の状況は？  " and rows[10]["text"] == "1"
    testimony = [r for r in rows if "testimony_id" in r]
    assert len(testimony) == 2
    for r in testimony:
        assert (r["session_id"], r["testimony_id"], r["speaker_id"], r["listener_id"]) == (
            session["session_id"], "witness_a_email_time", "witness_a", "刑事")
        assert "21時12分" in r["text"] and "カメラ" not in r["text"]
    expected = deepcopy(before)
    expected["dialogue_history"] = world["dialogue_history"]
    memories = world["actor_memories"]["刑事"][len(before["actor_memories"]["刑事"]):]
    expected["actor_memories"]["刑事"].extend(memories)
    assert world == expected
    assert len(memories) == 9
    assert all(m["kind"] == "dialogue_heard" and m["actor_id"] == "刑事" for m in memories)
    assert [m["source_utterance_id"] for m in memories] == [r["utterance_id"] for r in rows[1::2]]
    assert all(not {"text", "testimony_id", "reply_origin", "request_id"}.intersection(m) for m in memories)
    assert len({m["memory_id"] for m in memories}) == 9
    pairs = get_actor_memory_sources(world, "刑事")
    assert [reply for _, reply in pairs if reply] == rows[1::2]
    assert not get_actor_memory_sources(world, "愉快犯")
    assert not get_actor_memory_sources(world, "witness_a")
    assert project_dialogue_to_rc_memory(world, rows[0]["utterance_id"]) is None
    assert project_dialogue_to_rc_memory(world, rows[-1]["utterance_id"]) == memories[-1]
    assert record_actor_memory(world, memories[0]) == memories[0]
    assert world == expected
    bundle = build_rc_context_bundle("愉快犯", state, game.director)
    assert "21時12分" not in str(bundle) and "witness_a_email_time" not in str(bundle)
    say(game, "/end")
    assert session["status"] == "ended" and not dialogue.active(state)
    assert run(game, "wait").executed
    second = run(game, dialogue.START_ACTION, "witness_a")
    assert second.executed and second.value != session["session_id"]
    say(game, "/end")
    assert len(world["dialogue_history"]) == 2
    assert get_actor_memory_sources(world, "刑事") == pairs


def test_six_legacy_replies_load_inspect_and_resave(game, tmp_path, monkeypatch, capsys):
    """Synthetic 1 + 5 exchanges. Never open a user's save or run a provider."""
    world = game.director_world
    first = open_session(game)
    say(game, "当日")
    say(game, "/end")
    assert run(game, dialogue.START_ACTION, "witness_a").executed
    for question in ("こんにちは", "天気", "物音", "メール", "ありがとう"):
        say(game, question)
    say(game, "/end")
    replies = []
    for session in world["dialogue_history"]:
        for i in range(0, len(session["utterances"]), 2):
            question, answer = session["utterances"][i:i + 2]
            question["at"] = answer["at"] = 100 + len(replies)
            answer.pop("testimony_id", None)
            answer.update(reply_origin="openai", request_id=f"fixture-{len(replies)}")
            replies.append(deepcopy(answer))
    assert len(first["utterances"]) == 2 and len(replies) == 6
    world["actor_memories"]["刑事"] = [
        m for m in world["actor_memories"]["刑事"] if m["kind"] == "operation_progress"
    ]
    operation, = world["actor_memories"]["刑事"]
    callbacks = hud(game)
    callbacks.on_save()
    path = tmp_path / "director_world.yml"
    original = path.read_bytes()
    before = deepcopy(world)
    monkeypatch.setattr(dialogue, "_run_live", lambda *_: pytest.fail("Load must stay offline"))
    # Both loading an old file again and loading the upgraded copy must be idempotent.
    snapshots = []
    for step in range(3):
        callbacks.on_load()
        loaded = game.director_world
        assert loaded["dialogue_history"] == before["dialogue_history"]
        for key in ("actor_beliefs", "actor_discoveries", "clock_min", "investigation_progress"):
            assert loaded.get(key) == before.get(key)
        assert get_active_operation(loaded, "刑事") == get_active_operation(before, "刑事")
        pairs = get_actor_memory_sources(loaded, "刑事")
        assert pairs[0] == (operation, None)
        assert [r for m, r in pairs[1:]] == replies
        assert [m["at"] for m, r in pairs[1:]] == list(range(100, 106))
        assert get_recent_actor_memories(loaded, "刑事") == [m for m, _ in pairs[-5:]]
        assert project_pending_rc_memories(loaded) == []
        snapshots.append(deepcopy(loaded["actor_memories"]))
        pairs[1][1]["text"] = "detached"
        pairs[1][0]["summary"] = "detached"
        assert get_actor_memory_sources(loaded, "刑事")[1][1] == replies[0]
        assert loaded["actor_memories"] == snapshots[-1]
        if step < 2:
            assert path.read_bytes() == original
        if step == 1:
            callbacks.on_save()
    assert snapshots[0] == snapshots[1] == snapshots[2]
    capsys.readouterr()
    snapshot = deepcopy(loaded)
    callbacks.on_show_memories()
    report = capsys.readouterr().out
    assert "actor=刑事 dialogue_heard=6 operation_progress=1" in report
    for reply in replies:
        assert f"speaker=witness_a at={reply['at']} origin=openai" in report
        assert reply["utterance_id"] in report and reply["request_id"] not in report
    assert loaded == snapshot
    game.game_state["active_char"] = game.game_state["party"]["愉快犯"]
    callbacks.on_show_memories()
    other = capsys.readouterr().out
    assert "actor=愉快犯 dialogue_heard=0" in other and "witness_a" not in other
    path.write_text("clock_min: 4\n", encoding="utf-8")
    callbacks.on_load()
    assert get_actor_memory_sources(game.director_world, "刑事") == []


@pytest.mark.parametrize("damage", [
    "wrong_actor", "wrong_witness", "speaker", "listener", "question", "sid", "order",
    "bool_order", "missing_time", "time_mismatch", "blank", "id", "duplicate_id",
    "duplicate_session", "partial", "missing_row",
])
def test_only_complete_unambiguous_pairs_become_memory(game, damage):
    session = open_session(game)
    say(game, "メール")
    q, a = session["utterances"]
    world = {"dialogue_history": [session]}
    if damage == "wrong_actor":
        session["actor_id"] = "愉快犯"
    elif damage == "wrong_witness":
        session["witness_id"] = "other"
    elif damage == "speaker":
        a["speaker_id"] = "刑事"
    elif damage == "listener":
        a["listener_id"] = "愉快犯"
    elif damage == "question":
        q["listener_id"] = "other"
    elif damage == "sid":
        a["session_id"] = "other"
    elif damage == "order":
        a["order"] = 4
    elif damage == "bool_order":
        q["order"] = True
    elif damage == "missing_time":
        del a["at"]
    elif damage == "time_mismatch":
        a["at"] += 1
    elif damage == "blank":
        a["text"] = " "
    elif damage == "id":
        a["utterance_id"] = "wrong"
    elif damage == "duplicate_id":
        session["utterances"].append(deepcopy(a))
    elif damage == "duplicate_session":
        world["dialogue_history"].append(deepcopy(session))
    elif damage == "partial":
        session["utterances"].pop()
    elif damage == "missing_row":
        session["utterances"][0] = None
    before = deepcopy(world)
    assert project_pending_rc_memories(world) == []
    assert world == before


def test_load_skips_malformed_history_and_keeps_unknown_origin(game, capsys):
    session = open_session(game)
    say(game, "天気")
    say(game, "ありがとう")
    session["utterances"][0] = {}
    answer = session["utterances"][-1]
    del answer["reply_origin"]
    world = game.director_world
    world.pop("actor_memories")
    world.pop("operation_transition_history")
    world.pop("actor_beliefs")
    world["dialogue_history"].insert(0, None)
    callbacks = hud(game)
    callbacks.on_save()
    callbacks.on_load()
    loaded = game.director_world
    (memory, original), = get_actor_memory_sources(loaded, "刑事")
    assert original == answer and "reply_origin" not in original
    assert not loaded.get("actor_beliefs")
    callbacks.on_show_memories()
    assert "origin=unknown" in capsys.readouterr().out
    assert record_actor_memory(loaded, dict(memory, actor_id="愉快犯")) is None
    assert record_actor_memory(loaded, dict(memory, at=9999)) is None
    assert record_actor_memory({}, memory) is None
    loaded["dialogue_history"] = []
    assert get_recent_actor_memories(loaded, "刑事") == []
    assert get_actor_memory_sources(loaded, "刑事") == []


def test_partial_projection_uses_listener_and_preserves_conflicts(game, caplog):
    session = open_session(game)
    say(game, "こんにちは")
    say(game, "メール")
    world = game.director_world
    bucket = world["actor_memories"]["刑事"]
    missing = bucket.pop()
    game.game_state["active_char"] = game.game_state["party"]["愉快犯"]
    assert project_pending_rc_memories(world) == [missing]
    assert get_actor_memory_sources(world, "愉快犯") == []
    bucket[-1]["memory_id"] = "damaged"
    before = deepcopy(world)
    assert project_pending_rc_memories(world) == []
    assert "Conflicting dialogue memory" in caplog.text
    assert world == before
    assert [r for _, r in get_actor_memory_sources(world, "刑事") if r] == [session["utterances"][1]]


def test_hud_memory_key_inspects_without_action(game, tk_root, capsys):
    import tkinter as tk
    from types import SimpleNamespace
    from src.ui.director_hud import DirectorHUD

    session = open_session(game)
    say(game, "こんにちは")
    before = deepcopy(game.director_world)
    root = tk.Toplevel(tk_root)
    try:
        panel = SimpleNamespace(root=root, show_actor_mode_control=False, show_debug_controls=False)
        game.director_hud = panel
        hud(game).bind_to_hud()
        DirectorHUD._bind_keys(panel)
        root.update()
        root.focus_force()
        root.update()
        capsys.readouterr()
        for key in ("m", "M"):
            root.event_generate(f"<Key-{key}>")
            root.update()
            report = capsys.readouterr().out
            assert "dialogue_heard=1 operation_progress=1" in report
            assert session["utterances"][1]["utterance_id"] in report
        assert game.director_world == before
    finally:
        root.destroy()


def test_outside_rc_clock_budget_and_tick_recovery(game, monkeypatch):
    state, world = game.game_state, game.director_world
    session = open_session(game)
    trickster = state["party"]["愉快犯"]
    monkeypatch.setattr(dialogue, "get_rc_max_advance_minutes", lambda: 7)
    monkeypatch.setattr(sim, "get_rc_decision_interval_sec", lambda: 0.01)
    def tick():
        state["_rc_last_action_time"] = 0
        sim.rc_tick(trickster, state)
    monkeypatch.setattr(sim, "select_action", lambda actor, gs, choices:
                        next(c for c in choices if c.action_key == "observe"))
    tick()
    tick()
    assert world["clock_min"] == state["dialogue_rc_minutes"] == 6
    checkpoint = deepcopy(world)
    initial_ticks = len(game.scheduler._queue)
    tick()
    assert len(game.scheduler._queue) > initial_ticks
    assert world == checkpoint
    for action, args, actor, source in [
        ("wait", (), "愉快犯", "RC_AI"), ("observe", ("刑事",), "愉快犯", "RC_AI"),
        ("switch_character", ("刑事",), "愉快犯", "RC_AI"), ("attack", ("刑事",), "愉快犯", "RC_AI"),
        ("move_to_location", ("酒場",), "刑事", "GUI"), ("wait", (), "刑事", "CLI"),
        ("wait", (), "刑事", "HUD"), (dialogue.START_ACTION, ("witness_a",), "刑事", "GUI"),
    ]:
        assert not run(game, action, *args, actor=actor, source=source).executed
    callbacks = hud(game)
    callbacks.ai_step_once()
    callbacks._on_debug_location_change("酒場")
    assert world == checkpoint
    say(game, "  ")
    say(game, "ignored", "expired")
    assert state["dialogue_rc_minutes"] == 6
    say(game, "メール")
    assert session["utterances"][-1]["at"] == 6
    tick()
    assert world["clock_min"] == 9 and state["dialogue_rc_minutes"] == 3


def test_save_load_replays_confirmed_text_and_invalidates_input(game, tmp_path):
    state = game.game_state
    session = open_session(game)
    papers = ('1', 'true', 'null', '  空白 # と "引用"  ', '[メモ]', 'メール', '今日は寒いですね')
    for text in papers:
        say(game, text)
    saved = deepcopy(session["utterances"])
    callbacks = hud(game)
    callbacks.on_save()
    say(game, "保存していない発言")
    for _ in range(2):
        callbacks.on_load()
        assert not dialogue.active(state)
        record, = game.director_world["dialogue_history"]
        assert record["end_reason"] == "load" and record["utterances"] == saved
        messages = []
        while not dialogue.log_q.empty():
            messages.append(dialogue.log_q.get_nowait())
        last_clear = max(i for i, item in enumerate(messages) if item["mode"] == "dialogue_clear")
        assert [msg["text"] for msg in messages[last_clear + 1:] if msg["mode"] == "dialogue"] == [r["text"] for r in saved]
    assert run(game, dialogue.START_ACTION, "witness_a").executed
    say(game, "旧セッションの返答", session["session_id"])
    assert not dialogue.active(state)["utterances"]
    (tmp_path / "director_world.yml").write_text("clock_min: 4\n", encoding="utf-8")
    callbacks.on_load()
    assert game.director_world.get("dialogue_history", []) == []
    say(game, "1", session["session_id"])
    assert game.director_world["clock_min"] == 4


def test_stale_menu_choice_and_direct_command_cannot_start_after_move(game):
    choose(game)
    state = game.game_state
    actor = state["active_char"]
    choice, = [c for c in get_available_choices(actor, state) if c.action_key == dialogue.START_ACTION]
    assert run(game, "move_to_location", "酒場").executed
    before = deepcopy(game.director_world)
    sim.dispatch_console_input(state, actor, dialogue.ConsoleInput("1", None, None, choice), {})
    sim.dispatch_console_input(state, actor, "start_dialogue witness_a", {})
    assert game.director_world == before and not dialogue.active(state)


def test_game_quit_interrupts_without_inventing_utterances(game):
    from src.quit_helper import handle_quit
    session = open_session(game)
    with pytest.raises(SystemExit):
        handle_quit("quit", game.game_state)
    assert not game.game_state["running"] and not dialogue.active(game.game_state)
    assert session["end_reason"] == "quit" and session["utterances"] == []


def test_progress_after_contact_does_not_end_session(game):
    from src.actor_operations import clear_active_operation
    session = open_session(game)
    clear_active_operation(game.director_world, "刑事")
    say(game, "雑談")
    assert session["status"] == "open" and len(session["utterances"]) == 2


def test_tk_entry_player_loop_save_and_load(game, console, monkeypatch):
    from src import choice_ui

    state = game.game_state
    console.state["dialogue_npcs"] = state["dialogue_npcs"]
    choose(game)
    logs = Queue()
    monkeypatch.setattr(sim, "_hud_cbs", None)
    monkeypatch.setattr(sim, "event_q", console.events)
    for module in (sim, dialogue, choice_ui):
        monkeypatch.setattr(module, "log_q", logs)

    def until(condition):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            messages = []
            # Bound each frame to give Tk a chance to process Entry events.
            for _ in range(logs.qsize()):
                messages.append(logs.get_nowait())
            console.pump(*messages)
            if condition():
                return
            time.sleep(0.01)
        pytest.fail("Timed out waiting for the Tk console / simulation")

    def left():
        return console.turn.get("1.0", "end-1c")

    def right():
        return console.dialogue.get("1.0", "end-1c")

    def enter(text):
        console.entry.focus_force()
        console.root.update()
        console.entry.insert(0, text)
        console.entry.event_generate("<Return>")

    worker = threading.Thread(target=sim.player_loop, args=(state,), daemon=True)
    worker.start()
    try:
        until(lambda: "証人に話しかける" in left())
        number = next(line.split(".", 1)[0] for line in left().splitlines() if "証人に話しかける" in line)
        enter(number)
        until(lambda: "/end" in left())
        for i, text in enumerate(("こんにちは", "物音は？", "1", "送信履歴", "  雑談  "), 1):
            enter(text)
            until(lambda: right().count("証人A\n") == i)
        assert "21時12分" in right() and "  雑談  " in right()
        callbacks = hud(game)
        callbacks.on_save()
        view = right()
        enter("/end")
        until(lambda: "証人に話しかける" in left())
        callbacks.on_load()
        until(lambda: right() == view and not dialogue.active(state))
        assert len(game.director_world["dialogue_history"][0]["utterances"]) == 10
        assert not dialogue.active(state)
    finally:
        state["running"] = False
        worker.join(timeout=2)
    assert not worker.is_alive()


def test_save_waits_for_complete_exchange(game, monkeypatch):
    session = open_session(game)
    callbacks = hud(game)
    displaying = threading.Event()
    release = threading.Event()
    saving = threading.Event()
    saved = threading.Event()
    def delayed_display(state, utterance):
        displaying.set()
        assert release.wait(3)
    monkeypatch.setattr(dialogue, "_display", delayed_display)
    def save():
        saving.set()
        callbacks.on_save()
        saved.set()
    speaker = threading.Thread(target=say, args=(game, "メール"))
    writer = threading.Thread(target=save)
    speaker.start()
    try:
        assert displaying.wait(2)
        writer.start()
        assert saving.wait(2)
        assert not saved.wait(0.05)
    finally:
        release.set()
        speaker.join(3)
        if writer.ident is not None:
            writer.join(3)
    assert saved.is_set()
    callbacks.on_load()
    restored, = game.director_world["dialogue_history"]
    assert restored["utterances"] == session["utterances"] and len(restored["utterances"]) == 2
    assert get_actor_memory_sources(game.director_world, "刑事")[-1][1] == restored["utterances"][1]
