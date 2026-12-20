"""One authorized player turn -> one durable reservation -> at most one adapter call."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import yaml
from threading import Lock
from uuid import uuid4

from .config_loader import get_cfg
from .llm_adapters import MockAdapter, OpenAIAdapter, live_adapter, Response, _delivery
from .llm_budget import Ledger, JST, file_lock, production_directory
from .llm_policy import (LimitReached, SafetyError, cost, identifier, integer, permitted,
                         live_config, quote, read_config, require)

ROOT = Path(__file__).resolve().parents[2]

# Shared between game and Tk. Only the latter selects how to render these states.
STATUS = {
    "off": ("スタブ", "#888888"), "waiting": ("通信中", "#3483ce"),
    "success": ("通信成功", "#29844a"), "failed": ("通信失敗", "#e6ba32"),
    "unknown": ("課金額不明", "#e6ba32"), "limit": ("予算上限到達", "#ed5656"),
    "stop": ("安全停止", "#ed5656"),
}


def gate_mode(mode, forced):
    if forced or mode == "off":
        return "off"
    return "eligible" if mode == "dialogue_only" else "stop"


def _forced():
    return os.getenv("GM_USE_STUB", "0") not in ("", "0") or os.getenv("CI", "").lower() not in ("", "false", "0")


def _master():
    # Require the repository's simple block form and unique keys for the active controls.
    raw = (ROOT / "config.yml").read_text(encoding="utf-8")
    llm = yaml.safe_load(raw)["llm"]
    lines = [line.split("#", 1)[0].rstrip() for line in raw.splitlines() if line.split("#", 1)[0].strip()]
    require(lines.count("llm:") == 1 and sum(line.startswith("llm:") for line in lines) == 1)
    start = lines.index("llm:") + 1
    block = []
    for line in lines[start:]:
        if not line.startswith(" "):
            break
        block.append(line)
    for name, depth in (("mode", 2), ("rate_limit", 2), ("calls_per_minute", 4), ("calls_per_turn", 4)):
        require(sum(bool(re.match(" " * depth + name + ":", line)) for line in block) == 1)
    rate = llm["rate_limit"]
    require(integer(rate["calls_per_turn"], 1) == 1)
    return llm["mode"], min(6, integer(rate["calls_per_minute"], 1))


def game_mode():
    if _forced():
        return "off"
    try:
        state = gate_mode(get_cfg()["llm"]["mode"], False)
        if state == "eligible":
            require(_master()[0] == "dialogue_only")
        return state
    except (KeyError, TypeError, OSError, ValueError, SyntaxError, RecursionError):
        return "stop"


@dataclass(frozen=True)
class Turn:
    request_id: str
    session_id: str
    scope: str
    actor: str
    speaker: str
    listener: str
    prompt: str
    controller: str = "Player"
    purpose: str = "dialogue"
    action: str = "start_dialogue"


@dataclass(frozen=True)
class Result:
    status: str
    reason: str = ""
    text: str = ""
    origin: str = "mock"


class OfflineGateway:
    """Only injection point for offline verification. No live adapter selection."""
    def __init__(self, ledger, config_path, adapter, mode="dialogue_only", per_minute=None):
        require(type(adapter) in (MockAdapter, OpenAIAdapter), "offline_adapter_required")
        from tempfile import gettempdir
        directory = ledger.directory.resolve()
        require(directory.is_relative_to(gettempdir()), "test_directory_required")
        if os.getenv("LOCALAPPDATA"):
            require(directory != production_directory().resolve(), "test_directory_required")
        self.ledger = ledger
        self.config_path = config_path
        self.adapter = adapter
        self.mode = mode
        self.per_minute = per_minute
        self._issued = {}
        self._lock = Lock()

    def _issue_player_turn(self, session, scope, profile, question, request_id=None, *, prompt=None):
        # Called after GUI input, participant, location and session validation.
        require(session["actor_id"] == "刑事" and session["witness_id"] == "witness_a"
                and session["session_id"] == scope)
        # Standalone transport fixtures have no game history.
        payload = dict(role=profile["role"], personality=profile["personality"], question=question)
        turn = Turn(request_id or uuid4().hex, session["session_id"], scope, session["actor_id"],
                    session["witness_id"], session["actor_id"], prompt or json.dumps(payload, ensure_ascii=False))
        with self._lock:
            require(turn.request_id not in self._issued, "duplicate_request")
            self._issued[turn.request_id] = turn
        return turn

    def run(self, turn):
        if type(turn) is not Turn:
            return Result("stop", "untrusted_request")
        with self._lock:
            if self._issued.get(turn.request_id) is not turn:
                return Result("stop", "untrusted_request")
            del self._issued[turn.request_id]
        try:
            mode = gate_mode(self.mode, False)  # offline simulation, never overrides a live guard
            if mode != "eligible":
                return Result(mode, "mode")
            config = read_config(self.config_path)
            require(permitted(config, turn.controller, turn.purpose, turn.actor, turn.action),
                    "permission_denied")
            q = quote(config, turn.purpose)
            # The mock counts at most one token per UTF-8 byte, including the
            # entire serialized envelope. This is not a bound for a live provider.
            require(len(turn.prompt.encode("utf-8")) <= q["max_input"], "input_limit")
            minute = self.per_minute
            if minute is None:
                rate_limit = get_cfg()["llm"]["rate_limit"]
                integer(rate_limit["calls_per_turn"], 1)
                minute = rate_limit["calls_per_minute"]
            integer(minute, 1)
            with file_lock(self.ledger.flight_lock):
                receipt = self.ledger.reserve(turn.request_id, q, config, minute)
                return _deliver(self.ledger, self.adapter, turn, receipt, q, config["request"])
        except LimitReached as exc:
            return Result("limit", str(exc))
        except SafetyError as exc:
            return Result("stop", str(exc))
        except (OSError, TypeError, KeyError, ValueError, ArithmeticError, RecursionError):
            return Result("stop", "invalid_configuration_or_ledger")


def _deliver(ledger, adapter, turn, receipt, q, options):
    token = _delivery.set((adapter, turn, receipt))
    try:
        response = adapter.send(receipt, turn, q, options)
    except Exception:
        response = Response(reason="communication_failure")
    finally:
        _delivery.reset(token)
    return _settle(ledger, turn, q, response, getattr(adapter, "origin", "mock"))


def _settle(ledger, turn, q, response, origin):
    reason = response.reason
    usage = None
    if reason == "ok":
        try:
            require(response.usage is not None)
            cost(q, response.usage)  # Validate counts before retaining them for reconciliation.
            usage = response.usage
        except (TypeError, ValueError, ArithmeticError):
            reason = "unknown_usage"
        if response.model != q["model"] or response.tier != q["tier"]:
            reason = "price_mismatch"
    elif reason not in ("unsent", "communication_failure", "timeout", "unknown_usage"):
        reason = "communication_failure"

    def safe_label(value):
        try:
            return identifier(value)
        except SafetyError:
            return None

    result = dict(reason=reason, provider_id=safe_label(response.provider_id),
                  model=safe_label(response.model), tier=safe_label(response.tier), usage=usage)
    stop = ledger.finish(turn.request_id, result)
    if stop:
        return Result("stop", stop)
    if response.detail:
        if response.detail == "minute_http_limit":
            return Result("limit", response.detail)
        return Result("failed" if response.detail == "measurement_failed" else "stop", response.detail)
    if reason == "unknown_usage":
        return Result("unknown", reason)
    if reason != "ok":
        return Result("failed", reason)
    if not isinstance(response.text, str) or not response.text.strip():
        return Result("failed", "empty_response")
    return Result("success", text=response.text, origin=origin)


def _live_settings(ledger, turn):
    require(not _forced() and get_cfg()["llm"]["mode"] == "dialogue_only", "master_disabled")
    mode, minute = _master()
    require(mode == "dialogue_only", "master_disabled")
    config = live_config(ROOT, ledger.clock().astimezone(JST).date())
    require(turn.purpose == "dialogue" and turn.action == "start_dialogue"
            and turn.speaker == "witness_a" and turn.actor == turn.listener == "刑事"
            and turn.session_id == turn.scope and turn.scope
            and permitted(config, turn.controller, turn.purpose, turn.actor, turn.action), "permission_denied")
    return config, minute


def _run_live(state, turn):
    """Only the pending GUI turn can use the live ledger. Never wait for HTTP under world_lock."""
    from src.dialogue_service import valid_live_turn

    try:
        require(valid_live_turn(state, turn), "stale_turn")
        ledger = Ledger(production_directory())
        config, minute = _live_settings(ledger, turn)
        q = quote(config, turn.purpose)

        def before_http(measured):
            require(_live_settings(ledger, turn) == (config, minute), "settings_changed")
            require(valid_live_turn(state, turn), "stale_turn")
            ledger.before_http(turn.request_id, q, config, minute, measured)
            require(_live_settings(ledger, turn) == (config, minute), "settings_changed")
            require(valid_live_turn(state, turn), "stale_turn")

        adapter = live_adapter(config, before_http)
        with file_lock(ledger.flight_lock):
            require(valid_live_turn(state, turn), "stale_turn")
            receipt = ledger.reserve(turn.request_id, q, config, minute, live=True, max_http=adapter.max_http)
            return _deliver(ledger, adapter, turn, receipt, q, config["request"])
    except LimitReached as exc:
        return Result("limit", str(exc))
    except SafetyError as exc:
        if str(exc) in ("trial_exhausted", "not_authorized"):
            return Result("off", str(exc))
        return Result("stop", str(exc))
    except Exception:
        return Result("stop", "live_configuration_or_ledger")


def reflection_offer():
    """Local inspection only. The user must still confirm the exact quote per click."""
    from .llm_policy import strict_read
    require(not _forced(), "forced_stub")
    require(get_cfg()["llm"]["mode"] == "reflection_only" and _master()[0] == "reflection_only",
            "master_disabled")
    offer = strict_read(ROOT / "llm_reflection.yml")
    book = Ledger(production_directory())
    config, _ = _reflection_settings(book, offer)
    state = book.status(config)
    require(not state["stop"], state["stop"])
    require(state["trial"]["stage"] == "normal", "normal_required")
    amount = cost(quote(config, "memory_belief"))
    require(amount <= state["available"], "balance_limit")
    return offer, amount


def _reflection_settings(ledger, confirmed):
    require(not _forced() and get_cfg()["llm"]["mode"] == "reflection_only", "master_disabled")
    mode, minute = _master()
    require(mode == "reflection_only", "master_disabled")
    config = live_config(ROOT, ledger.clock().astimezone(JST).date(),
                         purpose="memory_belief", confirmed=confirmed)
    require(permitted(config, "Player", "memory_belief", "刑事", "think"), "permission_denied")
    require(config["measure_input"] is True, "no_verified_input_bound")
    return config, minute


def run_reflection(session, turn, confirmed):
    """One explicitly approved observation. No dialogue grant, automatic trigger or retry."""
    from src.rc_reflection import ReflectionSession
    try:
        require(type(session) is ReflectionSession and type(turn) is Turn
                and (turn.controller, turn.purpose, turn.actor, turn.action) ==
                    ("Player", "memory_belief", "刑事", "think")
                and turn.actor == turn.listener == turn.speaker
                and turn.scope == turn.session_id == session.scope, "untrusted_request")
        session.claim(turn)
        ledger = Ledger(production_directory())
        config, minute = _reflection_settings(ledger, confirmed)
        q = quote(config, turn.purpose)

        def current():
            require(session.valid(turn), "stale_thought")
            require(_reflection_settings(ledger, confirmed) == (config, minute), "settings_changed")

        def before_http(measured):
            current()
            ledger.before_http(turn.request_id, q, config, minute, measured)
            current()

        adapter = live_adapter(config, before_http)
        with file_lock(ledger.flight_lock):
            current()
            receipt = ledger.reserve(turn.request_id, q, config, minute, live=True,
                                     max_http=adapter.max_http, purpose=turn.purpose)
            return _deliver(ledger, adapter, turn, receipt, q, config["request"])
    except LimitReached as exc:
        return Result("limit", str(exc))
    except SafetyError as exc:
        return Result("stop", str(exc))
    except Exception:
        return Result("stop", "live_configuration_or_ledger")
