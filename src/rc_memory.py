"""Actor memories refer to committed Operation events or heard dialogue."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
import logging
from typing import Any


RC_MEMORY_SCHEMA_VERSION = "rc_memory_v0.1"
RC_MEMORY_KIND = "operation_progress"
DIALOGUE_HEARD = "dialogue_heard"
ACTOR_MEMORIES_KEY = "actor_memories"
RECENT_MEMORY_LIMIT = 5

_TRANSITION_SCHEMA_VERSION = "operation_transition_v0.1"
_TRANSITION_KIND = "operation_transition"
_DETECTIVE_ID = "刑事"
_WITNESS_ID = "witness_a"
_log = logging.getLogger(__name__)

_TRANSITION_REQUIRED_FIELDS = (
    "schema_version",
    "kind",
    "event_id",
    "actor_id",
    "operation_id",
    "operation_type",
    "from_phase",
    "to_phase",
    "completed_mini_goal_id",
    "next_mini_goal_id",
    "trigger_action_id",
    "world_condition",
)

_MEMORY_REQUIRED_FIELDS = (
    "schema_version",
    "memory_id",
    "kind",
    "memory_key",
    "actor_id",
    "summary",
    "source_event_id",
)

_SUPPORTED_TRANSITION_SIGNATURE = {
    "schema_version": _TRANSITION_SCHEMA_VERSION,
    "kind": _TRANSITION_KIND,
    "actor_id": _DETECTIVE_ID,
    "operation_type": "inquiry",
    "from_phase": "start",
    "to_phase": "target_selected",
    "completed_mini_goal_id": "mini_goal_choose_first_inquiry_target",
    "next_mini_goal_id": "mini_goal_take_first_testimony",
    "trigger_action_id": "choose_first_inquiry_target",
    "world_condition": "inquiry_target_chosen",
}


def _valid_required_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_line(row, sid, order, speaker, listener):
    return (
        isinstance(row, dict)
        and row.get("session_id") == sid
        and type(row.get("order")) is int and row["order"] == order
        and row.get("utterance_id") == f"{sid}:{order}"
        and row.get("speaker_id") == speaker and row.get("listener_id") == listener
        and type(row.get("at")) is int and row["at"] >= 0
        and _valid_required_string(row.get("text"))
    )


def _dialogue_pairs(world, *, diagnose=False):
    """Index unambiguous, complete pairs in this world only. Never consult active_char."""
    history = world.get("dialogue_history", [])
    if not isinstance(history, list):
        if diagnose:
            _log.warning("Invalid dialogue_history; skipped dialogue memory projection")
        return {}
    sessions = Counter()
    ids = Counter()
    for session in history:
        if not isinstance(session, dict):
            continue
        sid = session.get("session_id")
        if _valid_required_string(sid):
            sessions[sid] += 1
        rows = session.get("utterances")
        if isinstance(rows, list):
            ids.update(r["utterance_id"] for r in rows
                       if isinstance(r, dict) and _valid_required_string(r.get("utterance_id")))

    sources = {}
    skipped = 0
    for session in history:
        if not isinstance(session, dict):
            skipped += 1
            continue
        sid = session.get("session_id")
        actor, witness = session.get("actor_id"), session.get("witness_id")
        rows = session.get("utterances")
        if (not _valid_required_string(sid) or sessions[sid] != 1
                or (actor, witness) != (_DETECTIVE_ID, _WITNESS_ID)
                or not isinstance(rows, list)):
            skipped += 1
            continue
        skipped += len(rows) % 2
        for i in range(0, len(rows) - 1, 2):
            question, answer = rows[i:i + 2]
            if (not _valid_line(question, sid, i + 1, actor, witness)
                    or not _valid_line(answer, sid, i + 2, witness, actor)
                    or question["at"] != answer["at"]
                    or ids[question["utterance_id"]] != 1 or ids[answer["utterance_id"]] != 1):
                skipped += 1
                continue
            sources[answer["utterance_id"]] = (question, answer)
    if diagnose and skipped:
        _log.warning("Skipped %d unsupported, ambiguous or incomplete dialogue records", skipped)
    return sources


def _heard_memory(answer):
    actor = answer["listener_id"]
    source = "dialogue:" + answer["utterance_id"]
    return {
        "schema_version": RC_MEMORY_SCHEMA_VERSION,
        "memory_id": f"memory:{actor}:{source}",
        "kind": DIALOGUE_HEARD,
        "memory_key": "heard_utterance",
        "actor_id": actor,
        "source_event_id": source,
        "source_utterance_id": answer["utterance_id"],
        "session_id": answer["session_id"],
        "speaker_id": answer["speaker_id"],
        "at": answer["at"],
        "summary": "証人Aの発言を聞いた",
    }


def _verified_pair(memory, pairs):
    uid = memory.get("source_utterance_id")
    pair = pairs.get(uid) if _valid_required_string(uid) else None
    if pair and type(memory.get("at")) is int and memory == _heard_memory(pair[1]):
        return pair
    return None


def _expected_transition_event_id(event: dict) -> str:
    return ":".join(
        (
            _TRANSITION_KIND,
            event["actor_id"],
            event["operation_id"],
            event["from_phase"],
            event["to_phase"],
            event["completed_mini_goal_id"],
        )
    )


def _is_operation_memory(memory: Any) -> bool:
    if not isinstance(memory, dict):
        return False
    if any(
        not _valid_required_string(memory.get(field))
        for field in _MEMORY_REQUIRED_FIELDS
    ):
        return False
    if memory.get("schema_version") != RC_MEMORY_SCHEMA_VERSION:
        return False
    if memory.get("kind") != RC_MEMORY_KIND:
        return False
    expected_id = f'memory:{memory["actor_id"]}:{memory["source_event_id"]}'
    return memory.get("memory_id") == expected_id


def _find_existing_memory(bucket: list, memory: dict) -> dict | None:
    for existing in bucket:
        if not _is_operation_memory(existing):
            continue
        if existing.get("memory_id") == memory["memory_id"]:
            return existing
        if (
            existing.get("actor_id") == memory["actor_id"]
            and existing.get("source_event_id") == memory["source_event_id"]
        ):
            return existing
    return None


def build_rc_memory_from_transition(
    transition_event: dict | None,
) -> dict | None:
    """Return one deterministic RC Memory for the supported transition."""

    if not isinstance(transition_event, dict):
        return None
    if any(
        not _valid_required_string(transition_event.get(field))
        for field in _TRANSITION_REQUIRED_FIELDS
    ):
        return None
    if any(
        transition_event.get(field) != expected
        for field, expected in _SUPPORTED_TRANSITION_SIGNATURE.items()
    ):
        return None
    if transition_event["event_id"] != _expected_transition_event_id(
        transition_event
    ):
        return None

    actor_id = transition_event["actor_id"]
    source_event_id = transition_event["event_id"]
    return {
        "schema_version": RC_MEMORY_SCHEMA_VERSION,
        "memory_id": f"memory:{actor_id}:{source_event_id}",
        "kind": RC_MEMORY_KIND,
        "memory_key": "first_inquiry_target_selected",
        "actor_id": actor_id,
        "summary": "最初の聞き込み先を選んだ",
        "source_event_id": source_event_id,
    }


def _memory_bucket(world, actor_id):
    actors = world.setdefault(ACTOR_MEMORIES_KEY, {})
    if not isinstance(actors, dict):
        return None
    bucket = actors.setdefault(actor_id, [])
    return bucket if isinstance(bucket, list) else None


def _store_heard(world, answers, *, only_new=False):
    """Store validated replies for the single supported listener, in history order."""
    if not answers:
        return []
    bucket = _memory_bucket(world, answers[0]["listener_id"])
    if bucket is None:
        _log.warning("Invalid actor memory storage; dialogue history retained")
        return []
    existing = {}
    for item in bucket:
        if not isinstance(item, dict):
            continue
        if _valid_required_string(item.get("memory_id")):
            existing[item["memory_id"]] = item
        # A damaged ID must not cause a second record for the same utterance.
        if item.get("kind") == DIALOGUE_HEARD and _valid_required_string(item.get("source_utterance_id")):
            existing[f"memory:{_DETECTIVE_ID}:dialogue:{item['source_utterance_id']}"] = item
    stored = []
    for answer in answers:
        memory = _heard_memory(answer)
        key = memory["memory_id"]
        if key not in existing:
            bucket.append(memory)
            existing[key] = memory
        elif existing[key] != memory or type(existing[key].get("at")) is not int:
            _log.warning("Conflicting dialogue memory; preserved original records")
            continue
        elif only_new:
            continue
        stored.append(deepcopy(memory))
    return stored


def project_dialogue_to_rc_memory(world: dict, utterance_id: str) -> dict | None:
    """Only a committed reply can create a heard experience."""
    pair = _dialogue_pairs(world).get(utterance_id)
    if pair is None:
        _log.warning("Dialogue reply could not be verified; no memory recorded")
        return None
    stored = _store_heard(world, [pair[1]])
    return stored[0] if stored else None


def record_actor_memory(world: dict | None, memory: dict | None) -> dict | None:
    """Append one valid actor Memory and return a detached stored record."""
    if not isinstance(world, dict) or not isinstance(memory, dict):
        return None
    if memory.get("kind") == DIALOGUE_HEARD:
        pair = _verified_pair(memory, _dialogue_pairs(world))
        if pair is None:
            return None
        stored = _store_heard(world, [pair[1]])
        return stored[0] if stored else None
    if not _is_operation_memory(memory):
        return None
    bucket = _memory_bucket(world, memory["actor_id"])
    if bucket is None:
        return None
    existing = _find_existing_memory(bucket, memory)
    if existing is not None:
        return deepcopy(existing)
    bucket.append(deepcopy(memory))
    return deepcopy(memory)


def project_transition_to_rc_memory(
    world: dict | None,
    transition_event: dict | None,
) -> dict | None:
    """Build and record one supported transition Memory."""

    memory = build_rc_memory_from_transition(transition_event)
    if memory is None:
        return None
    return record_actor_memory(world, memory)


def project_pending_rc_memories(world: dict | None) -> list[dict]:
    """Project missing supported events in history order, returning new records."""

    if not isinstance(world, dict):
        return []
    history = world.get("operation_transition_history")
    if not isinstance(history, list):
        history = []

    added: list[dict] = []
    for transition_event in history:
        try:
            memory = build_rc_memory_from_transition(transition_event)
            if memory is None:
                continue

            actor_memories = world.get(ACTOR_MEMORIES_KEY)
            bucket = (
                actor_memories.get(memory["actor_id"])
                if isinstance(actor_memories, dict)
                else None
            )
            if isinstance(bucket, list):
                if _find_existing_memory(bucket, memory) is not None:
                    continue

            recorded = record_actor_memory(world, memory)
            if recorded is not None:
                added.append(deepcopy(recorded))
        except Exception:
            # A malformed or unexpectedly hostile event must not block later ones.
            continue
    pairs = _dialogue_pairs(world, diagnose=True)
    added.extend(_store_heard(world, [answer for _, answer in pairs.values()], only_new=True))
    return added


def _actor_records(world, actor_id):
    if not isinstance(world, dict) or not _valid_required_string(actor_id):
        return
    actors = world.get(ACTOR_MEMORIES_KEY)
    bucket = actors.get(actor_id) if isinstance(actors, dict) else None
    if not isinstance(bucket, list):
        return
    pairs = None
    for memory in bucket:
        if not isinstance(memory, dict) or memory.get("actor_id") != actor_id:
            continue
        if _is_operation_memory(memory):
            yield memory, None, None
        elif memory.get("kind") == DIALOGUE_HEARD and actor_id == _DETECTIVE_ID:
            if pairs is None:
                pairs = _dialogue_pairs(world)
            pair = _verified_pair(memory, pairs)
            if pair is not None:
                question, answer = pair
                yield memory, question, answer


def get_actor_experiences(world: dict, actor_id: str) -> dict[str, dict]:
    """Only witnessed content. The question shares the reply's verified Memory ID."""
    experiences = {}
    for memory, question, answer in _actor_records(world, actor_id):
        mid = memory["memory_id"]
        if mid in experiences:
            raise ValueError("Ambiguous actor memory")
        if answer is None:
            experiences[mid] = {"kind": RC_MEMORY_KIND, "summary": memory["summary"]}
        else:
            experiences[mid] = {
                "kind": DIALOGUE_HEARD, "at": answer["at"], "speaker": answer["speaker_id"],
                "said": question["text"], "heard": answer["text"],
            }
    return experiences


def get_actor_memory_sources(world: dict | None, actor_id: str) -> list:
    """All valid (memory, original reply or None for Operation) pairs, detached."""
    return deepcopy([(m, reply) for m, _, reply in _actor_records(world, actor_id)])


def get_actor_memory_ids(world: dict, actor_id: str) -> list[str]:
    """Validate references without copying private speech into the belief reader."""
    return [memory["memory_id"] for memory, _, _ in _actor_records(world, actor_id)]


def get_recent_actor_memories(
    world: dict | None,
    actor_id: str,
    *,
    limit: int = RECENT_MEMORY_LIMIT,
) -> list[dict]:
    """Return a detached oldest-to-newest window of valid actor Memories."""

    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        return []
    valid = [memory for memory, _, _ in _actor_records(world, actor_id)]
    return deepcopy(valid[-limit:])
