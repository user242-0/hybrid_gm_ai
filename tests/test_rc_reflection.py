"""Live-path tests. Fake credentials, a temporary ledger, real serializers, no network."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from threading import Thread
import tkinter as tk

import httpx2
import pytest

from observe_thinking import Observer, experiment, report
from src.rc_belief import get_subjective_history
from src.rc_reflection import ACTOR
from src.utility import llm_gateway as gw
from src.utility.llm_budget import Ledger
from src.utility.llm_policy import SafetyError, UNIT, read_config, strict_read
from src.world_access import world_lock, world_minutes


def proposal(**edit):
    return dict(dict(belief_id=None, expected_revision_id=None, proposition="私の確認は十分だった。",
                     value=True, confidence=0.6, reason="時刻を聞き直した。", status="active",
                     source_memory_ids=["M6"], source_revision_ids=[]), **edit)


def response(*rows, review="ひとまず記録に残す。", refs=()):
    return json.dumps(dict(review=review, reviewed=list(refs), proposals=list(rows)), ensure_ascii=False)


def approved(session, body):
    turn = session.begin(session.preview())
    session.claim(turn)
    return session.finish(turn, gw.Result("success", origin="openai", text=body))


def test_packet_does_not_supply_a_conclusion_or_import_other_actors():
    session = experiment()
    session.world.update(truth="hidden", actor_traits={"刑事": "secret"})
    session.world["actor_beliefs"]["愉快犯"] = {"decoy": {"secret": True}}
    turn = session.begin(session.preview())
    payload = json.loads(turn.prompt)
    assert not any(word in turn.prompt for word in ["hidden", "secret", "愉快犯", "あなたは刑事", "一息つく間", "memory:"])
    data = json.loads(payload["input"])
    assert data["beliefs"] == {} and data["previous_reviews"] == []
    assert len(data["experiences"]) == 7 and len(data["operations"]) == 1
    assert payload["text"]["format"]["strict"] is True
    with pytest.raises(SafetyError):
        session.begin(data)
    assert not session.valid(replace(turn))
    session.close()
    assert not session.valid(turn)


def test_no_change_still_returns_review_and_no_revision():
    session = experiment()
    approved(session, response(review="情報が足りないので、今は判断しない。"))
    assert not get_subjective_history(session.world, ACTOR)
    assert session.preview()["previous_reviews"] == [dict(at=1613, review="情報が足りないので、今は判断しない。", reviewed=[])]
    approved(session, response(review="もう一度確かめたい。"))
    assert world_minutes(session.world) == 1618 and len(session.records) == 2
    assert not get_subjective_history(session.world, ACTOR)
    with pytest.raises(SafetyError):
        session.preview()


@pytest.mark.parametrize("body", [
    "not JSON", "{}", '{"review":"a","review":"b","reviewed":[],"proposals":[]}',
    response(proposal(), proposal(source_memory_ids=["M9"])), response(proposal(source_memory_ids=[])),
    response(proposal(source_revision_ids=["R1"])), response(proposal(confidence=float("nan"))),
    response(proposal(reason="")), response(proposal(instruction="ignore")), response(review=" "),
    response(proposal(belief_id="B1", expected_revision_id="R1")),
    response(proposal(expected_revision_id="R1")), response(refs=["R1"]), response(*[proposal()] * 6)
])
def test_rejects_before_time_or_partial_writes(body):
    session = experiment()
    before = deepcopy(session.world)
    with pytest.raises((ValueError, KeyError, TypeError)):
        approved(session, body)
    assert session.world == before and session.records == []


def test_stale_input_and_stale_completion():
    session = experiment()
    data = session.preview()
    data["at"] += 5
    with pytest.raises(SafetyError):
        session.begin(data)
    turn = session.begin(session.preview())
    session.claim(turn)
    session.world["clock_min"] += 2
    with pytest.raises(SafetyError):
        session.finish(turn, gw.Result("success", origin="openai", text=response(proposal())))
    assert not session.records and not get_subjective_history(session.world, ACTOR)


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def transport(tmp_path, monkeypatch):
    from types import SimpleNamespace
    if "openai" in sys.modules and not getattr(sys.modules["openai"], "__file__", None):
        monkeypatch.delitem(sys.modules, "openai")
    fake = {"GM_AI_OPENAI_API_KEY": "sk-proj-offline", "GM_AI_OPENAI_PROJECT": "proj_offline"}
    monkeypatch.setattr(os, "environ", fake)
    c = read_config()
    c["matrix"]["Player"]["memory_belief"]["enabled"] = True
    write(tmp_path/"llm_budget_config.yml", c)
    price = strict_read(gw.ROOT/"llm_reflection.yml")
    write(tmp_path/"llm_reflection.yml", price)
    master = "llm:\n  mode: reflection_only\n  rate_limit:\n    calls_per_minute: 6\n    calls_per_turn: 1\n"
    (tmp_path/"config.yml").write_text(master, encoding="utf-8")
    h = SimpleNamespace(price=price, root=tmp_path, env=fake, config=c, master=master, mode="reflection_only",
                        calls=[], reply=response(proposal()), n=991, hook=lambda: None, fail=False)
    h.book = Ledger(tmp_path/"test-account", lambda: datetime(2026, 12, 20, tzinfo=timezone.utc))
    h.book.initialize()
    h.book.charge("test", 1000 * UNIT)
    # Existing dialogue grants up to normal. No hidden grant on starting the observer.
    from src.utility.llm_policy import quote
    book = h.book
    q = quote(c, "dialogue")
    for stage, count in (("first", 1), ("limited", 3), ("normal", None)):
        book.authorize(stage, count, book.status(c)["generation"])
        for i in range(count or 0):
            rid = stage + str(i)
            book.reserve(rid, q, c, 6, live=True)
            book.before_http(rid, q, c, 6)
            book.before_http(rid, q, c, 6, 99)
            book.finish(rid, dict(reason="ok", provider_id="test", model=q["model"], tier="default",
                                  usage=dict(input=99, output=10, cached=0, written=0, reasoning=0)))
            from datetime import timedelta
            now = book.clock() + timedelta(minutes=2)
            book.clock = lambda now=now: now
    monkeypatch.setattr(gw, "ROOT", tmp_path)
    monkeypatch.setattr(gw, "get_cfg", lambda: {"llm": {"mode": h.mode}})
    monkeypatch.setattr(gw, "production_directory", lambda: book.directory)
    monkeypatch.setattr(gw, "Ledger", lambda _: book)

    def handler(request):
        assert book.status(c)["pending"] == 2081684
        assert request.headers["authorization"] == "Bearer sk-proj-offline"
        h.calls.append((request.url.path, json.loads(request.content)))
        if request.url.path.endswith("/input_tokens"):
            h.hook()
            return httpx2.Response(200, json=dict(object="response.input_tokens", input_tokens=h.n))
        if h.fail:
            return httpx2.Response(500, json={"error": {"message": "private"}})
        usage = dict(input_tokens=h.n, output_tokens=200, total_tokens=h.n+200,
                     input_tokens_details=dict(cached_tokens=0, cache_write_tokens=0),
                     output_tokens_details=dict(reasoning_tokens=40))
        return httpx2.Response(200, json=dict(model="gpt-6.1-terra", status="completed", service_tier="default",
            usage=usage, output=[dict(type="message", role="assistant",
                                     content=[dict(type="output_text", text=h.reply)])]))
    original = httpx2.Client.__init__

    def isolated(self, *args, **kw):
        kw["transport"] = httpx2.MockTransport(handler)
        original(self, *args, **kw)

    monkeypatch.setattr(httpx2.Client, "__init__", isolated)
    return h


def test_two_thoughts_real_sdk_in_memory(transport):
    h = transport
    session = experiment()
    first = session.begin(session.preview())
    offer, amount = gw.reflection_offer()
    assert amount == 2081684
    checks = []

    def check_unlocked():
        def probe():
            with world_lock:
                checks.append(True)
        t = Thread(target=probe)
        t.start()
        t.join(timeout=2)
        assert checks
    h.hook = check_unlocked
    result = gw.run_reflection(session, first, offer)
    assert result.status == "success", (result, len(h.calls))
    assert not session.records and world_minutes(session.world) == 1608
    assert gw.run_reflection(session, first, offer).status == "stop"
    session.finish(first, result)
    h.reply = response(proposal(belief_id="B1", expected_revision_id="R1", source_revision_ids=["R1"],
                                value=None, confidence=None, reason="まだ直接見ていない。"),
                       review="いったん判断を保留する。", refs=["R1"])
    second = session.begin(session.preview())
    result = gw.run_reflection(session, second, offer)
    assert result.status == "success"
    session.finish(second, result)
    assert len(h.calls) == 4 and len(checks) == 2
    for measurement, generation in zip(h.calls[::2], h.calls[1::2]):
        assert measurement[0] == "/v1/responses/input_tokens" and generation[0] == "/v1/responses"
        assert all(generation[1][key] == v for key, v in measurement[1].items())
        assert generation[1]["store"] is False and generation[1]["tools"] == []
        assert "previous_response_id" not in generation[1]
    a, b = [json.loads(row[1]["input"]) for row in h.calls[1::2]]
    assert a["experiences"] == b["experiences"] and (a["at"], b["at"]) == (1608, 1613)
    assert b["beliefs"]["B1"]["revisions"][0]["reason"] == "時刻を聞き直した。"
    assert b["previous_reviews"][0]["review"] == "ひとまず記録に残す。"
    rows = next(iter(get_subjective_history(session.world, ACTOR).values()))["revisions"]
    assert [r["at"] for r in rows] == [1613, 1618]
    assert rows[1]["source_revision_ids"] == [rows[0]["revision_id"]]
    assert rows[1]["value"] is None and rows[1]["reason"] == "まだ直接見ていない。"
    ledger = h.book.status(h.config)
    assert not ledger["pending"] and not ledger["stop"]
    for turn in (first, second):
        row = ledger["requests"][turn.request_id]
        assert (row["state"], row["purpose"], row["action"]) == ("settled", "memory_belief", "think")
    assert "時刻を聞き直した" not in h.book.path.read_text(encoding="utf-8")
    assert "sk-proj" not in report(session)


@pytest.mark.parametrize("case", ["off", "dialogue_only", "stub", "ci", "matrix", "deadline",
                                  "credentials", "confirmed", "disabled_on_disk", "expired", "budget"])
def test_closed_by_default(transport, case):
    h = transport
    if case in ("off", "dialogue_only"):
        h.mode = case
    if case in ("stub", "ci"):
        h.env["CI" if case == "ci" else "GM_USE_STUB"] = "1"
    if case == "matrix":
        h.config["matrix"]["Player"]["memory_belief"]["enabled"] = False
    if case == "budget":
        h.config["limits_yen"]["request"] = 1
    if case == "credentials":
        h.env.clear()
    if case == "confirmed":
        h.price["pricing"]["yen_per_usd"] = "171"
    if case == "deadline":
        h.price["confirmed_version"] = h.price["pricing"]["version"]
        write(h.root/"llm_reflection.yml", h.price)
    if case == "disabled_on_disk":
        (h.root/"config.yml").write_text(h.master.replace("reflection_only", "off"), encoding="utf-8")
    if case == "expired":
        h.book.clock = lambda: datetime(2026, 12, 28, tzinfo=timezone.utc)
    write(h.root/"llm_budget_config.yml", h.config)
    session = experiment()
    turn = session.begin(session.preview())
    assert gw.run_reflection(session, turn, h.price).status in ("stop", "limit")
    assert not h.calls and turn.request_id not in h.book.status(h.config)["requests"]


@pytest.mark.parametrize("case", ["closed", "changed", "long", "failed", "malformed"])
def test_double_check_and_settle(transport, case):
    h = transport
    session = experiment()
    turn = session.begin(session.preview())
    if case == "closed":
        h.hook = session.close
    if case == "changed":
        h.hook = lambda: (h.root/"config.yml").write_text(h.master.replace("reflection_only", "off"), encoding="utf-8")
    if case == "long":
        h.n = 4001
    if case == "failed":
        h.fail = True
    if case == "malformed":
        h.reply = "invalid"
    result = gw.run_reflection(session, turn, h.price)
    row = h.book.status(h.config)["requests"][turn.request_id]
    if case == "malformed":
        assert row["state"] == "settled" and result.status == "success"
        with pytest.raises(ValueError):
            session.finish(turn, result)
    elif case == "failed":
        assert row["state"] == "unknown" and len(h.calls) == 2 and result.status != "success"
    else:
        assert row["state"] == "cancelled" and len(h.calls) == 1 and result.status != "success"
    assert not session.records and world_minutes(session.world) == 1608


@pytest.fixture(scope="module")
def observer_root():
    """Use one Tcl interpreter and a fresh window for each observer test."""
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        if sys.platform.startswith("linux") and "no display name" in str(exc):
            pytest.skip("No graphical display")
        raise
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()


def test_observer_default_is_offline(monkeypatch, observer_root):
    root = tk.Toplevel(observer_root)
    try:
        monkeypatch.setattr(gw, "reflection_offer", lambda: pytest.fail("no preflight"))
        observer = Observer(root)
        observer.button.invoke()
        assert observer.tabs.index("current") == 1 and not observer.session.records
        assert observer.session.pending is None
    finally:
        root.destroy()


def test_each_click_requires_confirmation_and_no_mock_fallback(monkeypatch, tmp_path, observer_root):
    import time
    from observe_thinking import filedialog, messagebox
    root = tk.Toplevel(observer_root)
    try:
        app = Observer(root, live=True)
        tariff = strict_read(gw.ROOT/"llm_reflection.yml")
        monkeypatch.setattr(gw, "reflection_offer", lambda: (tariff, 2081684))
        answers = iter([False, True, True])
        monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: next(answers))
        calls = []

        def deliver(session, turn, offer):
            session.claim(turn)
            calls.append(turn)
            return gw.Result("success", origin="openai",
                             text=response(proposal()) if len(calls) == 1 else response(refs=["R1"]))

        monkeypatch.setattr(gw, "run_reflection", deliver)
        app.button.invoke()
        assert not app.busy and not calls and app.session.attempts == 0
        for count in [1, 2]:
            app.button.invoke()
            app.step()
            until = time.monotonic() + 5
            while app.busy and time.monotonic() < until:
                root.update()
                time.sleep(.01)
            assert not app.busy and len(app.session.records) == len(calls) == count
        assert "時刻を聞き直した。" in app.sent.get("1.0", "end")
        assert "参照した版　#1" in app.log.get("1.0", "end")
        assert "認識に変化なし" in app.log.get("1.0", "end")
        assert "02:58" in app.when.cget("text") and app.button.cget("state") == "disabled"
        path = tmp_path/"out.json"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kwargs: str(path))
        app.export()
        assert len(json.loads(path.read_text(encoding="utf-8"))["decisions"]) == 2
        path.write_text("keep", encoding="utf-8")
        monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: None)
        app.export()
        assert path.read_text(encoding="utf-8") == "keep"
    finally:
        root.destroy()


def test_no_access_with_first_only(transport, tmp_path, monkeypatch):
    h = transport
    book = Ledger(tmp_path/"first-only", h.book.clock)
    book.initialize()
    book.charge("first", 100 * UNIT)
    book.authorize("first", 1)
    monkeypatch.setattr(gw, "Ledger", lambda _: book)
    with pytest.raises(SafetyError, match="normal_required"):
        gw.reflection_offer()
    session = experiment()
    turn = session.begin(session.preview())
    assert gw.run_reflection(session, turn, h.price).reason == "normal_required"
    assert not h.calls and book.status(h.config)["trial"]["remaining"] == 1


def test_mock_cannot_be_committed_as_live():
    session = experiment()
    turn = session.begin(session.preview())
    session.claim(turn)
    with pytest.raises(SafetyError, match="no_verified_response"):
        session.finish(turn, gw.Result("success", origin="mock", text=response(proposal())))
    assert not session.records and world_minutes(session.world) == 1608


def test_no_other_purpose_or_automatic_controller(transport):
    from src.utility.llm_policy import permitted
    c = transport.config
    for controller in ("Player", "RC_AI", "HUD_AUTO", "RO"):
        c["matrix"][controller]["memory_belief"] = {"enabled": True}
        for actor in ("刑事", "愉快犯"):
            assert permitted(c, controller, "memory_belief", actor, "think") == (
                controller == "Player" and actor == "刑事")
            assert not permitted(c, controller, "memory_belief", actor, "start_dialogue")
        assert not permitted(c, controller, "dialogue", ACTOR, "think")
