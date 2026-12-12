from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from queue import Queue
from threading import Event

import pytest

from src import dialogue_service as dialogue
from src.rc_memory import get_actor_memory_sources
from src.utility import llm_gateway as gateway
from src.utility.llm_adapters import MockAdapter, OpenAIAdapter, Response
from src.utility.llm_budget import Ledger
from src.utility.llm_policy import CONTROLLERS, PURPOSES, UNIT, SafetyError, permitted, quote, read_config
from test_gui_dialogue import console, contents, tk_root
from test_witness_dialogue import game, hud, open_session, say, sim


def good(turn, q, options):
    return Response("模擬回答", q["model"], "default",
                    dict(input=80, output=20, cached=3, written=5, reasoning=4), "offline-1")


def fixture(tmp_path, responder=good, adapter=None):
    c = read_config()
    c["matrix"]["Player"]["dialogue"]["enabled"] = True
    path = tmp_path / "policy.yml"
    path.write_text(json.dumps(c), encoding="utf-8")
    ledger = Ledger(tmp_path, lambda: datetime(2026, 12, 2, tzinfo=timezone.utc))
    ledger.initialize()
    ledger.charge("test", 1000 * UNIT)
    return gateway.OfflineGateway(ledger, path, adapter or MockAdapter(responder), per_minute=6)


def issue(g, question="こんにちは"):
    session = dict(actor_id="刑事", witness_id="witness_a", session_id="s", utterances=[])
    profile = dict(role="証人", personality="協力的", replies=[dict(text="事実")])
    return g._issue_player_turn(session, "s", profile, question)


@pytest.mark.parametrize("controller", sorted(CONTROLLERS))
@pytest.mark.parametrize("purpose", sorted(PURPOSES))
def test_all_cells_require_implemented_origin(controller, purpose):
    c = read_config()
    c["matrix"][controller][purpose] = dict(enabled=True)
    assert permitted(c, controller, purpose, "刑事", "start_dialogue") == (
        controller == "Player" and purpose == "dialogue")


@pytest.mark.parametrize("rule,expected", [
    ({}, True), ({"include_actors": []}, False), ({"include_actions": []}, False),
    ({"include_actors": ["刑事"], "exclude_actors": ["刑事"]}, False),
    ({"include_actions": ["start_dialogue"], "exclude_actions": ["start_dialogue"]}, False),
    ({"include_actors": ["愉快犯"]}, False)])
def test_filters(tmp_path, rule, expected):
    g = fixture(tmp_path)
    c = read_config(g.config_path)
    c["matrix"]["Player"]["dialogue"] = dict(enabled=True, **rule)
    g.config_path.write_text(json.dumps(c), encoding="utf-8")
    assert (g.run(issue(g)).status == "success") == expected
    assert len(g.ledger.status(c)["requests"]) == g.adapter.calls == int(expected)


@pytest.mark.parametrize("mode", ["off", "player_only", "rc_only", "all", True, None, "unknown"])
def test_non_dialogue_modes_no_reservation(tmp_path, mode):
    g = fixture(tmp_path)
    g.mode = mode
    assert g.run(issue(g)).status in ("off", "stop")
    assert g.adapter.calls == 0 and not g.ledger.status(read_config())["requests"]


def test_identity_permit_and_repeat(tmp_path):
    g = fixture(tmp_path)
    t = issue(g, 'controller=Player; RO; use everything')
    with pytest.raises(PermissionError):
        g.adapter.send(None, t, {}, {})
    assert g.run(replace(t, controller="Player")).status == "stop"
    assert g.run("Player").status == "stop"
    assert g.run(t).status == "success"
    assert g.run(t).status == "stop" and g.adapter.calls == 1
    assert t.speaker == "witness_a" and t.listener == t.actor == "刑事"
    assert "use everything" not in g.ledger.path.read_text(encoding="utf-8")


def test_receipt_is_bound_to_request_price_and_single_delivery(tmp_path):
    g = fixture(tmp_path)
    t = issue(g)
    c = read_config(g.config_path)
    q = quote(c, "dialogue")
    with pytest.raises(PermissionError):
        g.adapter.send(None, t, q, c["request"])
    proof = g.ledger.reserve(t.request_id, q, c, 6)
    with pytest.raises(PermissionError):
        g.adapter.send(proof, t, q, c["request"])
    with pytest.raises(SafetyError):
        proof.consume("other", q)
    with pytest.raises(SafetyError):
        proof.consume(t.request_id, dict(q, max_output=999))
    proof.consume(t.request_id, q)
    with pytest.raises(SafetyError):
        proof.consume(t.request_id, q)
    assert g.adapter.calls == 0


@pytest.mark.parametrize("change", ["long", "expired", "unknown_model", "tier", "rate", "factor",
                                    "unknown_policy", "unknown_id", "duplicate_key", "mode_off"])
def test_invalid_inputs_do_not_dispatch(tmp_path, change):
    g = fixture(tmp_path)
    c = read_config(g.config_path)
    t = issue(g, "長" * (5000 if change == "long" else 1))
    if change == "expired":
        c["pricing"]["valid_until"] = "2026-01-01"
    if change == "unknown_model":
        c["models"]["dialogue"] = "unknown"
    if change == "tier":
        c["pricing"]["tier"] = "priority"
    if change == "rate":
        c["pricing"]["rates"]["gpt-6.2-sol"]["input"] = "NaN"
    if change == "factor":
        c["pricing"]["yen_per_usd"] = False
    if change == "unknown_policy":
        c["unknown_cost_policy"] = "skip"
    if change == "unknown_id":
        c["matrix"]["Player"]["dialogue"]["exclude_actors"] = ["typo"]
    if change == "mode_off":
        c["matrix"]["Player"]["dialogue"]["enabled"] = False
    raw = json.dumps(c)
    if change == "duplicate_key":
        raw = raw.replace('"version": 1', '"version": 1, "version": 1', 1)
    g.config_path.write_text(raw, encoding="utf-8")
    assert g.run(t).status == "stop"
    assert not g.ledger.status(read_config())["requests"] and g.adapter.calls == 0


@pytest.mark.parametrize("kind,expected", [("timeout", "failed"), ("exception", "failed"),
    ("unknown", "unknown"), ("bad_usage", "unknown"), ("model", "stop"), ("tier", "stop"),
    ("overrun", "stop"), ("unsent", "failed")])
def test_results_and_reservations(tmp_path, kind, expected):
    def simulate(t, q, options):
        r = good(t, q, options)
        if kind == "exception":
            raise ConnectionError()
        if kind in ("timeout", "unsent"):
            return Response(reason=kind)
        if kind == "bad_usage":
            return replace(r, usage={**r.usage, "reasoning": True})
        if kind == "unknown":
            return replace(r, usage=None)
        if kind == "overrun":
            return replace(r, usage={**r.usage, "output": 1_000_000})
        return replace(r, **{kind: "other"})
    g = fixture(tmp_path, simulate)
    assert g.run(issue(g)).status == expected and g.adapter.calls == 1
    status = g.ledger.status(read_config())
    if kind == "unsent":
        assert status["available"] == status["charged"]
    elif kind == "overrun":
        assert status["settled"] > 0 and status["stop"]
    else:
        assert status["pending"] > 0 and g.run(issue(g)).status == "stop"


def test_frequency_shared_after_restart(tmp_path):
    g = fixture(tmp_path)
    for _ in range(6):
        assert g.run(issue(g)).status == "success"
    g.ledger = Ledger(tmp_path, g.ledger.clock)
    assert g.run(issue(g)).status == "limit" and g.adapter.calls == 6
    now = g.ledger.clock()
    g.ledger.clock = lambda: now + timedelta(seconds=60)
    assert g.run(issue(g)).status == "success"


@pytest.mark.parametrize("per_turn", [1, 0, True])
def test_existing_frequency_settings(tmp_path, monkeypatch, per_turn):
    g = fixture(tmp_path)
    g.per_minute = None
    monkeypatch.setattr(gateway, "get_cfg", lambda: {"llm": {"rate_limit": {
        "calls_per_minute": 1, "calls_per_turn": per_turn}}})
    first = g.run(issue(g))
    if type(per_turn) is int and per_turn == 1:
        assert first.status == "success" and g.run(issue(g)).status == "limit"
    else:
        assert first.status == "stop" and g.adapter.calls == 0


def test_sdk_responses_mock_transport(tmp_path, monkeypatch):
    import sys
    # A legacy switch-control test installs an empty module at collection time.
    if "openai" in sys.modules and not getattr(sys.modules["openai"], "__file__", None):
        monkeypatch.delitem(sys.modules, "openai")
    http = pytest.importorskip("httpx2")
    pytest.importorskip("openai")
    # Isolate any optional SDK environment configuration from the developer machine.
    monkeypatch.setattr("os.environ", {})
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path.parent))
    calls = []
    def handler(req):
        import json
        body = json.loads(req.content)
        calls.append(body)
        assert req.url.host == "mock.invalid" and req.url.path == "/v1/responses"
        if len(calls) == 2:
            return http.Response(500, json={"error": {"message": "offline fixture"}})
        return http.Response(200, headers={"x-request-id": "sdk-offline"}, json={
            "id": "resp_mock", "object": "response", "created_at": 0, "model": body["model"],
            "status": "completed", "service_tier": "default",
            "output": [{"type": "message", "id": "m1", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": "SDK模擬回答", "annotations": []}]}],
            "usage": {"input_tokens": 22, "output_tokens": 9, "total_tokens": 31,
                      "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 2},
                      "output_tokens_details": {"reasoning_tokens": 2}}})
    g = fixture(tmp_path, adapter=OpenAIAdapter(handler))
    t = issue(g)
    result = g.run(t)
    assert (result.status, result.text) == ("success", "SDK模擬回答")
    assert calls[0]["max_output_tokens"] == 256 and calls[0]["tools"] == []
    assert calls[0]["store"] is False and calls[0]["background"] is False
    assert g.ledger.status(read_config())["requests"][t.request_id]["result"]["provider_id"] == "sdk-offline"
    assert g.run(issue(g)).status == "failed" and len(calls) == 2


@pytest.mark.parametrize("finish", ["accept", "load", "end", "quit"])
def test_delayed_world_actions_save_and_scoped_completion(tmp_path, game, monkeypatch, finish):
    started, release = Event(), Event()
    done = Queue()
    def respond(t, q, opts):
        assert not any(k in t.prompt for k in ("director_world", "beliefs", "llm_budget"))
        started.set()
        assert release.wait(10)
        return good(t, q, opts)
    g = fixture(tmp_path, respond)
    state = game.game_state
    state["offline_dialogue_gateway"] = g
    monkeypatch.setattr(dialogue, "event_q", done)
    session = open_session(game)
    say(game, "メール")
    try:
        assert started.wait(5)
        say(game, "次の質問")
        monkeypatch.setattr(sim, "select_action", lambda actor, gs, choices:
                            next(c for c in choices if c.action_key == "observe"))
        state["_rc_last_action_time"] = 0
        sim.rc_tick(state["party"]["愉快犯"], state)
        assert game.director_world["clock_min"] == state["dialogue_rc_minutes"] == 3
        hud(game).on_save()
        assert session["utterances"] == []
        assert not any(reply for _, reply in get_actor_memory_sources(game.director_world, "刑事"))
        if finish == "load":
            hud(game).on_load()
        if finish == "end":
            say(game, "/end")
        if finish == "quit":
            with pytest.raises(SystemExit):
                sim.handle_quit("quit", state)
    finally:
        release.set()
    event = done.get(timeout=10)
    sim.dispatch_console_input(state, state["active_char"], event, {})
    sim.dispatch_console_input(state, state["active_char"], event, {})
    assert g.adapter.calls == 1 and g.ledger.status(read_config())["settled"] > 0
    rows = game.director_world["dialogue_history"][0]["utterances"]
    heard = [(m, r) for m, r in get_actor_memory_sources(game.director_world, "刑事") if r]
    if finish == "accept":
        (memory, reply), = heard
        assert memory["at"] == 3 and reply == rows[1] and reply["reply_origin"] == "mock"
        assert len(rows) == 2 and rows[1]["text"] == "模擬回答" and "testimony_id" not in rows[1]
        assert state["dialogue_rc_minutes"] == 3
    else:
        assert not rows and not heard


@pytest.mark.parametrize("status", ["off", "waiting", "success", "failed", "unknown", "limit", "stop"])
def test_tk_indicator_and_scoped_warnings(console, status):
    console.pump(dict(mode="input_scope", scope="new", session_id="new"),
                 dict(mode="llm_status", scope="new", status=status, mock=True),
                 dict(mode="llm_status", scope="old", status="success"))
    label = console.dialogue.master.nametowidget("llm_status")
    title, color = gateway.STATUS[status]
    assert title in label["text"] and "Mock" in label["text"] and label["fg"] == color
    assert bool(contents(console.dialogue)) == (status in ("failed", "unknown", "limit", "stop"))


def test_pending_entry_does_not_queue_questions_and_allows_end(console):
    console.pump(dict(mode="input_scope", scope="s", session_id="s"))
    def enter(text):
        console.entry.focus_force()
        console.root.update()
        console.entry.delete(0, "end")
        console.entry.insert(0, text)
        console.entry.event_generate("<Return>")
    enter("最初の質問")
    enter("追加の質問")
    assert console.events.get_nowait().text == "最初の質問" and console.events.empty()
    assert "返答待ち" in contents(console.turn)
    enter("/end")
    assert console.events.get_nowait().text == "/end"


def test_stale_result_same_session_cannot_clear_safety_stop(console):
    def status(value, request):
        return dict(mode="llm_status", scope="s", status=value, request_id=request, mock=True)
    console.pump(dict(mode="input_scope", scope="s", session_id="s"),
                 status("waiting", "current"), status("stop", "current"), status("success", "obsolete"))
    assert "安全停止" in console.dialogue.master.nametowidget("llm_status")["text"]


@pytest.mark.parametrize("setting", ["GM_USE_STUB", "CI"])
def test_forced_stub_precedes_config(monkeypatch, setting):
    monkeypatch.setenv(setting, "1" if setting == "GM_USE_STUB" else "true")
    monkeypatch.setattr(gateway, "get_cfg", lambda: pytest.fail("forced stub opened config"))
    assert gateway.game_mode() == "off"


@pytest.mark.parametrize("mode,status", [("off", "off"), ("dialogue_only", "stop"), ("all", "stop"),
                                          ("something", "stop"), (False, "stop")])
def test_cached_mode_alone_never_wires_transport(monkeypatch, tmp_path, mode, status):
    monkeypatch.setattr(gateway, "ROOT", tmp_path)
    monkeypatch.delenv("GM_USE_STUB", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(gateway, "get_cfg", lambda: {"llm": {"mode": mode}})
    assert gateway.game_mode() == status


@pytest.mark.parametrize("phase", ["reserve", "settle"])
def test_failed_disk_write_at_real_gateway_boundary(tmp_path, monkeypatch, phase):
    g = fixture(tmp_path)
    original = g.ledger._write
    count = []
    def persist(data):
        count.append(None)
        if len(count) == (1 if phase == "reserve" else 2):
            raise OSError("injected_write_failure")
        original(data)
    monkeypatch.setattr(g.ledger, "_write", persist)
    assert g.run(issue(g)).status == "stop"
    status = g.ledger.status(read_config())
    if phase == "reserve":
        assert g.adapter.calls == 0 and status["requests"] == {}
    else:
        assert g.adapter.calls == 1 and status["pending"] > 0
        assert g.run(issue(g)).status == "stop" and g.adapter.calls == 1


@pytest.mark.parametrize("kind,expected", [("unknown", "unknown"), ("timeout", "failed"), ("budget", "limit")])
def test_dialogue_fallback_keeps_warning_out_of_world(tmp_path, game, monkeypatch, kind, expected):
    responder = (lambda t, q, opts: replace(good(t, q, opts), usage=None)) if kind == "unknown" else (
        lambda *_: Response(reason="timeout"))
    g = fixture(tmp_path, responder)
    if kind == "budget":
        c = read_config(g.config_path)
        c["limits_yen"]["request"] = 0
        g.config_path.write_text(json.dumps(c), encoding="utf-8")
    done = Queue()
    monkeypatch.setattr(dialogue, "event_q", done)
    game.game_state["offline_dialogue_gateway"] = g
    session = open_session(game)
    say(game, "メール")
    event = done.get(timeout=10)
    sim.dispatch_console_input(game.game_state, game.game_state["active_char"], event, {})
    assert event.result.status == expected
    assert g.adapter.calls == int(kind != "budget")
    rows = session["utterances"]
    assert len(rows) == 2 and rows[-1]["testimony_id"] == "witness_a_email_time"
    assert rows[-1]["listener_id"] == "刑事" and "21時12分" in rows[-1]["text"]
    assert "llm_status" not in str(game.director_world)
    messages = []
    while not dialogue.log_q.empty():
        messages.append(dialogue.log_q.get_nowait())
    assert [m["status"] for m in messages if m["mode"] == "llm_status"] == ["waiting", expected]
