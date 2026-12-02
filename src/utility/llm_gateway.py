"""One authorized player turn -> one durable reservation -> at most one adapter call."""
from dataclasses import dataclass
import json
import os
from threading import Lock
from uuid import uuid4

from .config_loader import get_cfg
from .llm_adapters import MockAdapter, OpenAIAdapter, Response, _delivery
from .llm_budget import file_lock, production_directory
from .llm_policy import (LimitReached, SafetyError, cost, identifier, integer, permitted,
                         quote, read_config, require)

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


def game_mode():
    if os.getenv("GM_USE_STUB") == "1" or os.getenv("CI", "").lower() not in ("", "false", "0"):
        return "off"
    try:
        state = gate_mode(get_cfg()["llm"]["mode"], False)
    except (KeyError, TypeError, OSError, ValueError):
        return "stop"
    # No live transport or verified real-model token bound in this release.
    return "stop" if state == "eligible" else state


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

    def _issue_player_turn(self, session, scope, profile, question, request_id=None):
        # Called after GUI input, participant, location and session validation.
        # Only the witness profile and the last two exchanges can reach the adapter.
        require(session["actor_id"] == "刑事" and session["witness_id"] == "witness_a"
                and session["session_id"] == scope)
        payload = dict(instructions="証人自身が経験したことだけを日本語で答えてください。",
                       role=profile["role"], personality=profile["personality"],
                       knowledge=[r["text"] for r in profile["replies"]],
                       history=[(u["speaker_id"], u["text"]) for u in session["utterances"][-4:]],
                       question=question)
        turn = Turn(request_id or uuid4().hex, session["session_id"], scope, session["actor_id"],
                    session["witness_id"], session["actor_id"], json.dumps(payload, ensure_ascii=False))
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
                token = _delivery.set((self.adapter, turn, receipt))
                try:
                    response = self.adapter.send(receipt, turn, q, config["request"])
                except Exception:
                    response = Response(reason="communication_failure")
                finally:
                    _delivery.reset(token)
                return self._settle(turn, q, response)
        except LimitReached as exc:
            return Result("limit", str(exc))
        except SafetyError as exc:
            return Result("stop", str(exc))
        except (OSError, TypeError, KeyError, ValueError, ArithmeticError, RecursionError):
            return Result("stop", "invalid_configuration_or_ledger")

    def _settle(self, turn, q, response):
        reason = response.reason
        usage = None
        if reason == "ok":
            if response.model != q["model"] or response.tier != q["tier"]:
                reason = "price_mismatch"
            else:
                try:
                    require(response.usage is not None)
                    cost(q, response.usage)
                    usage = response.usage
                except (TypeError, ValueError, ArithmeticError):
                    reason = "unknown_usage"
        elif reason not in ("unsent", "communication_failure", "timeout"):
            reason = "communication_failure"

        def safe_label(value):
            try:
                return identifier(value)
            except SafetyError:
                return None

        result = dict(reason=reason, provider_id=safe_label(response.provider_id),
                      model=safe_label(response.model), tier=safe_label(response.tier), usage=usage)
        stop = self.ledger.finish(turn.request_id, result)
        if stop:
            return Result("stop", stop)
        if reason == "unknown_usage":
            return Result("unknown", reason)
        if reason != "ok":
            return Result("failed", reason)
        if not isinstance(response.text, str) or not response.text.strip():
            return Result("failed", "empty_response")
        return Result("success", text=response.text)
