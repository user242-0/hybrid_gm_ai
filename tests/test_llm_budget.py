import json
import multiprocessing
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts.llm_budget import main
from src.utility import llm_budget as budget
from src.utility.llm_policy import CONFIG, UNIT, LimitReached, SafetyError, cost, quote, read_config

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def settings():
    return read_config(CONFIG)


def proposal(config, amount=UNIT):
    q = quote(config, "dialogue")
    q.update(rates=dict(input=str(amount - 1), cached="1", written="1", output="1"), max_input=1, max_output=1,
             yen_per_usd="1", cost_factor="1", margin="1")
    return q


def outcome(q, usage=None):
    return dict(reason="ok", model=q["model"], tier="default", provider_id="id-1",
                usage=usage or dict(input=1, output=1, cached=0, written=0, reasoning=1))


def account(path, clock=lambda: NOW):
    ledger = budget.Ledger(path, clock)
    ledger.initialize()
    ledger.charge("first", 1000 * UNIT)
    return ledger


@pytest.mark.parametrize("scope", ["request", "launch", "day", "month", "balance"])
@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_each_boundary(tmp_path, scope, delta):
    c = settings()
    ledger = budget.Ledger(tmp_path, lambda: NOW)
    ledger.initialize()
    ledger.charge("first", UNIT if scope == "balance" else 10 * UNIT)
    if scope != "balance":
        c["limits_yen"][scope] = 1
    q = proposal(c, UNIT + delta)
    if delta <= 0:
        ledger.reserve("one", q, c, 6)
        assert ledger.status(c)["pending"] == UNIT + delta
    else:
        with pytest.raises(LimitReached):
            ledger.reserve("one", q, c, 6)
        assert ledger.status(c)["requests"] == {}


def test_reopen_rollover_settlement_and_clock_rollback(tmp_path):
    times = [datetime(2026, 11, 30, 14, 59, tzinfo=timezone.utc)]
    ledger = account(tmp_path, lambda: times[0])
    c = settings()
    q = proposal(c)
    ledger.reserve("one", q, c, 6)
    times[0] += timedelta(minutes=2)
    ledger.finish("one", outcome(q))
    ledger.finish("one", outcome(q))
    other = budget.Ledger(tmp_path, lambda: times[0], launch="next-process")
    status = other.status(c)
    assert status["month"]["settled"] == status["day"]["settled"] == status["launch"]["settled"] == 0
    assert status["settled"] == UNIT and status["requests"]["one"]["day"] == "2026-11-30"
    other.charge("first", 1000 * UNIT)
    assert other.status(c)["available"] == 999 * UNIT
    with pytest.raises(SafetyError):
        other.reserve("one", q, c, 6)
    times[0] -= timedelta(days=1)
    with pytest.raises(SafetyError):
        other.reserve("two", q, c, 6)
    assert other.status(c)["stop"] == "clock_rollback"


def test_price_snapshot_overrun_and_conflicting_settlement(tmp_path):
    c = settings()
    ledger = account(tmp_path)
    q = proposal(c)
    ledger.reserve("one", q, c, 6)
    original = outcome(q)
    q["rates"]["input"] = "2"
    original["usage"]["input"] = 2
    assert ledger.finish("one", original) == "overrun"
    assert ledger.status(c)["settled"] == 2 * UNIT - 1
    assert ledger.finish("one", original) == "overrun"
    original["provider_id"] = "another"
    with pytest.raises(SafetyError):
        ledger.finish("one", original)
    c["unknown_cost_policy"] = "reserve_and_continue"
    with pytest.raises(SafetyError):
        ledger.reserve("two", q, c, 6)


def test_decimal_cache_write_reasoning_and_rounding():
    q = proposal(settings())
    q.update(rates=dict(input="2", cached="0.1", written="2.5", output="10"),
             max_input=10, max_output=20, yen_per_usd="1.01")
    assert cost(q) == 228
    assert cost(q, dict(input=10, cached=2, written=4, output=20, reasoning=19)) == 221


@pytest.mark.parametrize("policy", ["block", "reserve_and_continue"])
def test_unknown_policy_and_explicit_resolution(tmp_path, policy):
    c = settings()
    c["unknown_cost_policy"] = policy
    q = proposal(c)
    ledger = account(tmp_path)
    ledger.reserve("one", q, c, 6)
    unknown = dict(reason="unknown_usage", model=q["model"], tier="default", usage=None, provider_id="p")
    ledger.finish("one", unknown)
    if policy == "block":
        with pytest.raises(SafetyError):
            ledger.reserve("two", q, c, 6)
    else:
        ledger.reserve("two", q, c, 6)
        assert ledger.status(c)["pending"] == 2 * UNIT
        ledger.resolve("two", 77)
    ledger.resolve("one")
    row = ledger.status(c)["requests"]["one"]
    assert row["result"] == unknown and row["resolution"]["method"] == "full_reserve"
    with pytest.raises(SafetyError):
        ledger.resolve("one", 0)


@pytest.mark.parametrize("stage", ["lock", "write", "fsync", "replace", "marker"])
def test_reservation_failure_and_orphan(tmp_path, monkeypatch, stage):
    ledger = account(tmp_path)
    c = settings()
    def fail(*args, **kwargs):
        raise OSError("fixture")
    with monkeypatch.context() as patch:
        if stage == "lock":
            patch.setattr(budget, "file_lock", fail)
        elif stage == "write":
            patch.setattr(budget, "NamedTemporaryFile", fail)
        elif stage == "fsync":
            patch.setattr(os, "fsync", fail)
        elif stage == "replace":
            patch.setattr(os, "replace", fail)
        else:
            original = budget.atomic_write
            patch.setattr(budget, "atomic_write", lambda path, raw:
                          fail() if path == ledger.marker else original(path, raw))
        with pytest.raises(OSError):
            ledger.reserve("one", proposal(c), c, 6)
    if stage == "marker":
        with pytest.raises(SafetyError):
            ledger.status(c)
    else:
        assert ledger.status(c)["requests"] == {}


@pytest.mark.parametrize("corruption", ["missing", "duplicate", "nan", "bool", "negative",
                                       "rollback", "bad_id", "version", "amount"])
def test_never_repairs_invalid_ledger(tmp_path, corruption):
    ledger = account(tmp_path)
    c = settings()
    before = ledger.path.read_bytes()
    ledger.reserve("one", proposal(c), c, 6)
    data = json.loads(ledger.path.read_bytes())
    if corruption == "missing":
        ledger.path.unlink()
    elif corruption == "rollback":
        ledger.path.write_bytes(before)
    elif corruption == "duplicate":
        ledger.path.write_bytes(b'{"version":1,"version":1}')
    else:
        if corruption in ("nan", "bool", "negative"):
            data["charges"]["first"]["amount"] = {"nan": float("nan"), "bool": True, "negative": -1}[corruption]
        elif corruption == "bad_id":
            data["ledger_id"] += "x"
        elif corruption == "version":
            data["version"] = 2
        else:
            data["requests"]["one"]["reserved"] += 1
        ledger.path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises((OSError, ValueError)):
        ledger.status(c)
    with pytest.raises(SafetyError):
        ledger.initialize()


def _race(path, ready, start, result, request):
    c = settings()
    ledger = budget.Ledger(path, lambda: NOW)
    ready.put(True)
    start.wait(15)
    try:
        with budget.file_lock(ledger.flight_lock):
            ledger.reserve(request, proposal(c), c, 6)
    except (OSError, ValueError):
        result.put(False)
    else:
        result.put(True)


def _interrupt(path, stage, ready):
    ledger = budget.Ledger(path, lambda: NOW)
    c = settings()
    with budget.file_lock(ledger.flight_lock):
        ledger.reserve("interrupted", proposal(c), c, 6)
        if stage != "before_send":
            (path / "mock_sent").write_text("1")
        if stage == "after_response":
            outcome(proposal(c))
        ready.set()
        ready = multiprocessing.Event()
        ready.wait(30)


def test_processes_cannot_share_last_yen(tmp_path):
    c = settings()
    ledger = budget.Ledger(tmp_path, lambda: NOW)
    ledger.initialize()
    ledger.charge("one", UNIT)
    ctx = multiprocessing.get_context("spawn")
    ready, start, result = ctx.Queue(), ctx.Event(), ctx.Queue()
    workers = [ctx.Process(target=_race, args=(tmp_path, ready, start, result, str(i))) for i in range(2)]
    for worker in workers:
        worker.start()
    for _ in workers:
        assert ready.get(timeout=15)
    start.set()
    assert sorted(result.get(timeout=15) for _ in workers) == [False, True]
    for worker in workers:
        worker.join(15)
        assert worker.exitcode == 0
    assert ledger.status(c)["available"] == 0


@pytest.mark.parametrize("stage", ["before_send", "after_send", "after_response"])
def test_terminated_sender_holds_reservation(tmp_path, stage):
    ledger = account(tmp_path)
    c = settings()
    ctx = multiprocessing.get_context("spawn")
    ready = ctx.Event()
    worker = ctx.Process(target=_interrupt, args=(tmp_path, stage, ready))
    worker.start()
    try:
        assert ready.wait(15)
        with pytest.raises((OSError, SafetyError)):
            ledger.resolve("interrupted")
    finally:
        worker.terminate()
        worker.join(15)
    assert (tmp_path / "mock_sent").exists() == (stage != "before_send")
    assert ledger.status(c)["pending"] == UNIT
    with pytest.raises(SafetyError):
        ledger.reserve("new", proposal(c), c, 6)
    ledger.resolve("interrupted")
    assert ledger.status(c)["settled"] == UNIT


def test_cli_zero_init_status_readonly_and_charge_id(tmp_path):
    path = tmp_path / "sandbox"
    prefix = ["--sandbox", str(path)]
    assert main(prefix + ["status"]) == 2 and not path.exists()
    assert main(prefix + ["init"]) == 0
    assert main(prefix + ["charge", "--id", "first", "--initial"]) == 0
    before = [(p.name, p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(path.iterdir())]
    for command in (["status"], ["pending"], ["charge", "--id", "first", "--initial"]):
        assert main(prefix + command) == 0
    assert [(p.name, p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(path.iterdir())] == before
