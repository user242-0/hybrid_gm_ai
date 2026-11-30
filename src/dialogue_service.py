"""One local conversation. Only dialogue_history belongs to the saved world."""
from dataclasses import dataclass
from functools import wraps
from threading import RLock
from uuid import uuid4

from src.event_bus import log_q
from src.operation_reader import get_active_operation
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
    profile = state["dialogue_npcs"][witness]
    reply = next((r for r in profile["replies"] if any(word in event.text for word in r["keywords"])),
                 {"text": profile["unknown"]})
    order = len(session["utterances"]) + 1
    at = _time(world)
    question = _utterance(session, actor, witness, event.text, order, at)
    answer = _utterance(session, witness, actor, reply["text"], order + 1, at)
    if "testimony_id" in reply:
        answer["testimony_id"] = reply["testimony_id"]
    session["utterances"].extend((question, answer))
    state["dialogue_rc_minutes"] = 0
    _display(state, question)
    _display(state, answer)
    return True


def restore_view(state, world):
    """Called at the Load boundary; replay the new world's records without appending."""
    state.pop("dialogue_session", None)
    state.pop("dialogue_rc_minutes", None)
    _input_mode(state)
    log_q.put({"mode": "dialogue_clear"})
    for session in world.get("dialogue_history", []):
        if session.get("status") == "open":
            _close(session, world, "load")
        for utterance in session["utterances"]:
            _display(state, utterance)
