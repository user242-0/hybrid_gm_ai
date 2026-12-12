"""One local conversation. Save confirmed exchanges and their listener's memories."""
from dataclasses import dataclass, field
from functools import wraps
from threading import RLock, Thread
from uuid import uuid4

from src.event_bus import event_q, log_q
from src.utility.llm_adapters import stub_reply
from src.dialogue_context import build
from src.utility.llm_gateway import Result, Turn, game_mode, _run_live
from src.operation_reader import get_active_operation
from src.rc_memory import project_dialogue_to_rc_memory
from src.utility.config_loader import get_rc_max_advance_minutes


START_ACTION = "start_dialogue"
BACKGROUND_ACTIONS = frozenset({"wait", "observe"})

# The HUD thread can load a world while the simulation thread confirms a turn.
# Serialize these short state transitions with the existing command lifecycles.
world_lock = RLock()


def serialized(function):
    @wraps(function)
    def run(*args, **kwargs):
        with world_lock:
            return function(*args, **kwargs)
    return run


@dataclass(frozen=True)
class ConsoleInput:
    """An Entry submission stamped with the mode and Choice shown by Tk."""
    text: str
    scope: str | None
    session_id: str | None
    choice: object | None = None
    submission_id: str = field(default_factory=lambda: uuid4().hex)


@dataclass(frozen=True)
class GuiInput(ConsoleInput):
    """Only the Tk entry creates this event in the game."""


@dataclass(frozen=True)
class DialogueCompletion:
    turn: Turn
    result: Result


def active(state):
    return state.get("dialogue_session")


def _time(world):
    # Match the two clock formats accepted by ActionPipeline.
    if world.get("t_min") is not None:
        return world["t_min"]
    clock = world.get("clock")
    if isinstance(clock, dict) and all(k in clock for k in ("day", "hour", "minute")):
        return (clock["day"] - 1) * 1440 + clock["hour"] * 60 + clock["minute"]
    return world.get("clock_min", 0)


def contact_operation(state, actor_id, witness_id):
    world = state.get("director_world")
    if not isinstance(world, dict) or active(state):
        return None
    actor = state.get("active_char")
    profile = state.get("dialogue_npcs", {}).get(witness_id)
    if not profile or getattr(actor, "name", None) != actor_id or getattr(actor, "is_npc", True):
        return None
    condition = profile["contact"]
    locations = world.get("actor_locations")
    if (actor_id != condition["actor"] or not isinstance(locations, dict)
            or locations.get(actor_id) != profile["location"]):
        return None
    operation = get_active_operation(world, actor_id)
    if not operation or operation.get("status") != "active" or operation.get("actor_id") != actor_id:
        return None
    goal = operation.get("mini_goal")
    if not isinstance(goal, dict) or not isinstance(operation.get("id"), str):
        return None
    if (operation.get("type") == condition["operation_type"]
            and operation.get("phase") == condition["phase"]
            and goal.get("id") == condition["mini_goal"] and goal.get("status") == "active"):
        return operation.get("id")
    return None


def background_allowed(state, actor_id, action, args, source, minutes):
    session = active(state)
    if not session:
        return True
    return (source == "RC_AI" and actor_id == "愉快犯"
            and actor_id not in (session["actor_id"], session["witness_id"])
            and action in BACKGROUND_ACTIONS and not args and minutes > 0
            and state["dialogue_rc_minutes"] + minutes <= get_rc_max_advance_minutes())


def _input_mode(state, session_id=None):
    state.pop("dialogue_gui_session", None)
    state.pop("dialogue_pending", None)
    state.pop("dialogue_submissions", None)
    scope = session_id or uuid4().hex
    state["dialogue_input_scope"] = scope
    log_q.put({"mode": "input_scope", "scope": scope, "session_id": session_id})


def try_start(state, actor, actor_id, args, source, minutes):
    if (source != "GUI" or actor is not state.get("active_char") or minutes not in (None, 0)
            or len(args) != 1 or not isinstance(args[0], str)):
        return None
    witness_id = args[0]
    operation_id = contact_operation(state, actor_id, witness_id)
    if not operation_id:
        return None
    world = state["director_world"]
    profile = state["dialogue_npcs"][witness_id]
    session = {
        "session_id": uuid4().hex, "actor_id": actor_id, "witness_id": witness_id,
        "operation_id": operation_id, "location": profile["location"],
        "started_at": _time(world), "status": "open", "utterances": [],
    }
    world.setdefault("dialogue_history", []).append(session)
    state["dialogue_session"] = session
    state["dialogue_rc_minutes"] = 0
    _input_mode(state, session["session_id"])
    log_q.put({"mode": "turn", "reset": True, "text":
               f"{profile['name']}と会話中です。自由に入力してください。 /end で会話を終えます。"})
    return session["session_id"]


def _close(session, world, reason):
    session.update(status="ended" if reason == "player" else "interrupted",
                   ended_at=_time(world), end_reason=reason)


@serialized
def end(state, reason):
    session = state.pop("dialogue_session", None)
    if session:
        _close(session, state["director_world"], reason)
        state.pop("dialogue_rc_minutes", None)
        _input_mode(state)


def _display(state, utterance):
    speaker = utterance["speaker_id"]
    profile = state.get("dialogue_npcs", {}).get(speaker, {})
    log_q.put({"mode": "dialogue", "speaker": profile.get("name", speaker), "text": utterance["text"]})


def _utterance(session, speaker, listener, text, order, at):
    sid = session["session_id"]
    return {"utterance_id": f"{sid}:{order}", "session_id": sid, "order": order,
            "speaker_id": speaker, "listener_id": listener, "text": text, "at": at}


@serialized
def receive(state, event):
    """Accept one complete exchange or /end only in its original live session."""
    session = active(state)
    if (not session or event.session_id != session["session_id"]
            or event.scope != state.get("dialogue_input_scope") or not event.text.strip()):
        return False
    world = state["director_world"]
    actor, witness = session["actor_id"], session["witness_id"]
    if (getattr(state.get("active_char"), "name", None) != actor
            or world.get("actor_locations", {}).get(actor) != session["location"]):
        end(state, "contact_lost")
        return False
    if event.text.strip() == "/end":
        end(state, "player")
        return True
    seen = state.setdefault("dialogue_submissions", set())
    if event.submission_id in seen:
        return False
    seen.add(event.submission_id)
    if state.get("dialogue_pending"):
        log_q.put({"mode": "note", "text": "返答を待っています。/end で終了できます。"})
        return False
    state["dialogue_rc_minutes"] = 0
    profile = state["dialogue_npcs"][witness]
    reply = stub_reply(profile, event.text)
    gateway = state.get("offline_dialogue_gateway")
    mock = gateway is not None
    mode = "eligible" if mock else game_mode()
    if mode != "eligible":
        _status(event.scope, mode, False)
        _commit(state, session, event.text, reply)
        return True
    try:
        prompt = build(profile, world["dialogue_history"], session, event.text)
        if mock:
            turn = gateway._issue_player_turn(session, event.scope, profile, event.text, event.submission_id,
                                              prompt=prompt)
        else:
            turn = Turn(event.submission_id, session["session_id"], event.scope, actor, witness, actor, prompt)
    except (KeyError, TypeError, ValueError):
        _status(event.scope, "stop", mock, "invalid_context")
        _commit(state, session, event.text, reply)
        return True
    state["dialogue_pending"] = (turn, world, event, reply, mock)
    _status(event.scope, "waiting", mock, request_id=turn.request_id)

    def generate():
        try:
            result = gateway.run(turn) if mock else _run_live(state, turn)
        except Exception:
            result = Result("stop", "worker_error")
        event_q.put(DialogueCompletion(turn, result))

    try:
        Thread(target=generate, daemon=True).start()
    except RuntimeError:
        complete(state, DialogueCompletion(turn, Result("stop", "worker_unavailable")))
    return True


def _status(scope, status, mock, reason="", request_id=None):
    log_q.put(dict(mode="llm_status", scope=scope, request_id=request_id, status=status, mock=mock, reason=reason))


@serialized
def valid_live_turn(state, turn):
    pending = state.get("dialogue_pending")
    session = active(state)
    if not pending or pending[0] is not turn or not session:
        return False
    _, world, event, _, mock = pending
    actor = state.get("active_char")
    return (not mock and type(event) is GuiInput and event.submission_id == turn.request_id
            and state.get("running") is True and world is state["director_world"]
            and session.get("status") == "open" and world["dialogue_history"][-1] is session
            and session["session_id"] == event.session_id == event.scope == turn.scope
            == state.get("dialogue_gui_session") == state["dialogue_input_scope"]
            and session["actor_id"] == turn.actor == getattr(actor, "name", None)
            and not getattr(actor, "is_npc", True) and session["witness_id"] == turn.speaker
            and world["actor_locations"].get(turn.actor) == session["location"]
            == state["dialogue_npcs"][turn.speaker]["location"])


@serialized
def complete(state, event):
    pending = state.get("dialogue_pending")
    session = active(state)
    if not pending or pending[0] is not event.turn or not session:
        return False
    turn, world, submitted, fallback, mock = state.pop("dialogue_pending")
    if (state.get("running") is False or world is not state["director_world"]
            or session["session_id"] != turn.session_id or state["dialogue_input_scope"] != turn.scope
            or (session["actor_id"], session["witness_id"]) != (turn.listener, turn.speaker)):
        return False
    if (getattr(state.get("active_char"), "name", None) != turn.actor
            or world["actor_locations"].get(turn.actor) != session["location"]):
        end(state, "contact_lost")
        return False
    result = event.result
    _status(turn.scope, result.status, mock, result.reason, turn.request_id)
    reply = ({"text": result.text, "reply_origin": "mock" if mock else result.origin,
              "request_id": turn.request_id} if result.status == "success" else fallback)
    _commit(state, session, submitted.text, reply)
    return True


def _commit(state, session, text, reply):
    actor, witness = session["actor_id"], session["witness_id"]
    order = len(session["utterances"]) + 1
    at = _time(state["director_world"])
    question = _utterance(session, actor, witness, text, order, at)
    answer = _utterance(session, witness, actor, reply["text"], order + 1, at)
    answer["reply_origin"] = reply.get("reply_origin", "stub")
    if "request_id" in reply:
        answer["request_id"] = reply["request_id"]
    if "testimony_id" in reply:
        answer["testimony_id"] = reply["testimony_id"]
    session["utterances"].extend((question, answer))
    # Under world_lock, after acceptance and before Save or presentation.
    project_dialogue_to_rc_memory(state["director_world"], answer["utterance_id"])
    _display(state, question)
    _display(state, answer)


def restore_view(state, world):
    """Called at the Load boundary; replay the new world's records without appending."""
    state.pop("dialogue_session", None)
    state.pop("dialogue_rc_minutes", None)
    _input_mode(state)
    log_q.put({"mode": "dialogue_clear"})
    history = world.get("dialogue_history")
    if not isinstance(history, list):
        return
    for session in history:
        if not isinstance(session, dict) or not isinstance(session.get("utterances"), list):
            continue
        if session.get("status") == "open":
            _close(session, world, "load")
        for utterance in session["utterances"]:
            if (isinstance(utterance, dict) and isinstance(utterance.get("speaker_id"), str)
                    and isinstance(utterance.get("text"), str)):
                _display(state, utterance)
