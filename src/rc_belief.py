"""Operation snapshots and independently revised, actor-owned subjective beliefs."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
import math
import re
from typing import Any
from uuid import uuid4

from src.rc_memory import get_actor_memory_ids
from src.world_access import world_lock, world_minutes


RC_BELIEF_SCHEMA_VERSION = "rc_belief_v0.1"
RC_BELIEF_KIND = "operation_state"
ACTOR_BELIEFS_KEY = "actor_beliefs"
SUBJECTIVE = "subjective"
_SUBJECTIVE_VERSION = "subjective_v1"
_STATE = ("proposition", "value", "confidence", "status")

_MEMORY_SCHEMA_VERSION = "rc_memory_v0.1"
_MEMORY_KIND = "operation_progress"
_DETECTIVE_ID = "刑事"
_BELIEF_ID = "first_inquiry_target_selected"

_MEMORY_REQUIRED_FIELDS = (
    "schema_version",
    "memory_id",
    "kind",
    "memory_key",
    "actor_id",
    "summary",
    "source_event_id",
)

_BELIEF_REQUIRED_STRING_FIELDS = (
    "schema_version",
    "belief_id",
    "kind",
    "actor_id",
    "proposition",
)

_BELIEF_CORE_FIELDS = (
    "schema_version",
    "belief_id",
    "kind",
    "actor_id",
    "proposition",
    "value",
    "confidence",
)

_SUPPORTED_MEMORY_SIGNATURE = {
    "schema_version": _MEMORY_SCHEMA_VERSION,
    "kind": _MEMORY_KIND,
    "memory_key": _BELIEF_ID,
    "actor_id": _DETECTIVE_ID,
}


def _valid_required_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_source_memory_ids(value: Any) -> bool:
    if not isinstance(value, list) or not value:
        return False
    if any(not _valid_required_string(item) for item in value):
        return False
    return len(value) == len(set(value))


def _is_valid_belief(belief: Any) -> bool:
    if not isinstance(belief, dict):
        return False
    if any(
        not _valid_required_string(belief.get(field))
        for field in _BELIEF_REQUIRED_STRING_FIELDS
    ):
        return False
    if belief.get("schema_version") != RC_BELIEF_SCHEMA_VERSION or belief["kind"] != RC_BELIEF_KIND:
        return False
    if type(belief.get("value")) is not bool:
        return False
    confidence = belief.get("confidence")
    if type(confidence) is not float or not math.isfinite(confidence):
        return False
    return _valid_source_memory_ids(belief.get("source_memory_ids"))


def _same_belief_content(existing: dict, incoming: dict) -> bool:
    return all(existing.get(field) == incoming.get(field) for field in _BELIEF_CORE_FIELDS)


def build_rc_belief_from_memory(
    memory: dict | None,
) -> dict | None:
    """Return one deterministic Belief for the supported RC Memory."""

    if not isinstance(memory, dict):
        return None
    if any(
        not _valid_required_string(memory.get(field))
        for field in _MEMORY_REQUIRED_FIELDS
    ):
        return None
    if any(
        memory.get(field) != expected
        for field, expected in _SUPPORTED_MEMORY_SIGNATURE.items()
    ):
        return None

    actor_id = memory["actor_id"]
    source_event_id = memory["source_event_id"]
    expected_memory_id = f"memory:{actor_id}:{source_event_id}"
    if memory["memory_id"] != expected_memory_id:
        return None

    return {
        "schema_version": RC_BELIEF_SCHEMA_VERSION,
        "belief_id": _BELIEF_ID,
        "kind": RC_BELIEF_KIND,
        "actor_id": actor_id,
        "proposition": "最初の聞き込み先は選定済みである",
        "value": True,
        "confidence": 1.0,
        "source_memory_ids": [memory["memory_id"]],
    }


def update_actor_belief(
    world: dict | None,
    belief: dict | None,
) -> dict | None:
    """Store or reinforce one valid current Belief snapshot."""

    if not isinstance(world, dict) or not _is_valid_belief(belief):
        return None

    actor_id = belief["actor_id"]
    belief_id = belief["belief_id"]

    if ACTOR_BELIEFS_KEY in world:
        actor_beliefs = world.get(ACTOR_BELIEFS_KEY)
        if not isinstance(actor_beliefs, dict):
            return None
    else:
        actor_beliefs = None

    bucket = None
    if actor_beliefs is not None and actor_id in actor_beliefs:
        bucket = actor_beliefs[actor_id]
        if not isinstance(bucket, dict):
            return None

    if isinstance(bucket, dict) and belief_id in bucket:
        existing = bucket[belief_id]
        if not _is_valid_belief(existing):
            return None
        if not _same_belief_content(existing, belief):
            return None

        existing_sources = existing["source_memory_ids"]
        new_sources = [
            source_id
            for source_id in belief["source_memory_ids"]
            if source_id not in existing_sources
        ]
        if not new_sources:
            return deepcopy(existing)

        updated = deepcopy(existing)
        updated["source_memory_ids"].extend(new_sources)
        bucket[belief_id] = updated
        return deepcopy(updated)

    if actor_beliefs is None:
        actor_beliefs = {}
        world[ACTOR_BELIEFS_KEY] = actor_beliefs
    if actor_id not in actor_beliefs:
        bucket = {}
        actor_beliefs[actor_id] = bucket

    stored_belief = deepcopy(belief)
    bucket[belief_id] = stored_belief
    return deepcopy(stored_belief)


def project_memory_to_rc_belief(
    world: dict | None,
    memory: dict | None,
) -> dict | None:
    """Build and update one supported RC Belief from a Memory record."""

    belief = build_rc_belief_from_memory(memory)
    if belief is None:
        return None
    return update_actor_belief(world, belief)


def project_pending_rc_beliefs(world: dict | None) -> list[dict]:
    """Project pending Memories, returning only Beliefs that changed."""

    if not isinstance(world, dict):
        return []
    actor_memories = world.get("actor_memories")
    if not isinstance(actor_memories, dict):
        return []

    changed: list[dict] = []
    for bucket_actor_id, bucket in actor_memories.items():
        if not _valid_required_string(bucket_actor_id) or not isinstance(bucket, list):
            continue
        for memory in bucket:
            try:
                belief = build_rc_belief_from_memory(memory)
                if belief is None or belief["actor_id"] != bucket_actor_id:
                    continue

                actor_beliefs = world.get(ACTOR_BELIEFS_KEY)
                belief_bucket = (
                    actor_beliefs.get(bucket_actor_id)
                    if isinstance(actor_beliefs, dict)
                    else None
                )
                existing = (
                    belief_bucket.get(belief["belief_id"])
                    if isinstance(belief_bucket, dict)
                    else None
                )
                if (
                    _is_valid_belief(existing)
                    and _same_belief_content(existing, belief)
                    and all(
                        source_id in existing["source_memory_ids"]
                        for source_id in belief["source_memory_ids"]
                    )
                ):
                    continue

                updated = update_actor_belief(world, belief)
                if updated is not None:
                    changed.append(deepcopy(updated))
            except Exception:
                # One malformed Memory must not block later catch-up work.
                continue
    return changed


@dataclass(frozen=True)
class BeliefChange:
    """One explicit proposal. Reuse the same object for a retry of a formation."""

    actor_id: str
    proposition: str
    value: bool | None
    confidence: float | None
    reason: str
    status: str = "active"
    source_memory_ids: tuple[str, ...] = ()
    source_revision_ids: tuple[str, ...] = ()
    belief_id: str | None = None
    expected_revision_id: str | None = None
    _formation_id: str = field(init=False, default_factory=lambda: "B" + uuid4().hex)


def _valid_state(row):
    if not _valid_required_string(row.get("proposition")) or not _valid_required_string(row.get("reason")):
        return False
    if (row.get("status") not in ("active", "withdrawn")
            or type(row.get("at")) is not int or row["at"] < 0
            or not _valid_ids(row.get("source_memory_ids"))
            or not _valid_ids(row.get("source_revision_ids"))):
        return False
    value, confidence = row["value"], row["confidence"]
    if value is None:
        return confidence is None
    return (type(value) is bool and type(confidence) in (float, int)
            and 0 <= confidence <= 1 and math.isfinite(confidence))


def _valid_ids(ids):
    return isinstance(ids, list) and (not ids or _valid_source_memory_ids(ids))


def _valid_references(world, actor_id, rows, revisions):
    # Game minutes can coincide. An actor-wide sequence orders references even then.
    memories = None
    for row in rows:
        for rid in row["source_revision_ids"]:
            if rid not in revisions or revisions[rid]["sequence"] >= row["sequence"]:
                return False
        if row["source_memory_ids"]:
            if memories is None:
                memories = Counter(get_actor_memory_ids(world, actor_id))
            if any(memories[mid] != 1 for mid in row["source_memory_ids"]):
                return False
    return True


def _history(world, actor_id, bucket):
    """Validate the actor's graph before use. A bad graph never becomes a new empty one."""
    histories, revisions, sequences = {}, {}, set()
    for bid, item in bucket.items():
        if not isinstance(item, dict) or item.get("kind") != SUBJECTIVE:
            continue
        rows = item.get("revisions")
        if (set(item) != {"schema_version", "actor_id", "kind", "belief_id", "current_revision_id", "revisions"}
                or not isinstance(bid, str) or not re.fullmatch("B[0-9a-f]{32}", bid)
                or item.get("belief_id") != bid or item.get("actor_id") != actor_id
                or item.get("schema_version") != _SUBJECTIVE_VERSION
                or not isinstance(rows, list) or not rows):
            return None
        previous = 0
        for row in rows:
            if not isinstance(row, dict) or set(row) != {
                *_STATE, "reason", "revision_id", "sequence", "at", "source_memory_ids", "source_revision_ids"
            }:
                return None
            rid, seq = row["revision_id"], row["sequence"]
            if (not isinstance(rid, str) or not re.fullmatch("R[0-9a-f]{32}", rid)
                    or rid in revisions or type(seq) is not int or seq <= previous or seq in sequences
                    or not _valid_state(row)):
                return None
            sequences.add(seq)
            previous = seq
            revisions[rid] = row
        if item.get("current_revision_id") != rows[-1]["revision_id"]:
            return None
        histories[bid] = item

    if not _valid_references(world, actor_id, revisions.values(), revisions):
        return None
    return histories


def get_subjective_history(world: dict, actor_id: str) -> dict:
    """Detached histories including withdrawals. Never repair corrupt data on read."""
    with world_lock:
        actors = world.get(ACTOR_BELIEFS_KEY) if isinstance(world, dict) else None
        if not isinstance(actors, dict) or not _valid_required_string(actor_id):
            return {}
        bucket = actors.get(actor_id)
        if not isinstance(bucket, dict):
            return {}
        return deepcopy(_history(world, actor_id, bucket) or {})


def apply_subjective_belief(world: dict, change: BeliefChange) -> dict | None:
    """Compare and append atomically. None means rejected, with no world mutation."""
    if not isinstance(world, dict) or not isinstance(change, BeliefChange):
        return None
    actor = change.actor_id
    if not _valid_required_string(actor) or any(
        not isinstance(ids, (list, tuple)) for ids in (change.source_memory_ids, change.source_revision_ids)
    ):
        return None
    with world_lock:
        actors = world.get(ACTOR_BELIEFS_KEY, {})
        bucket = actors.get(actor, {}) if isinstance(actors, dict) else None
        if not isinstance(bucket, dict):
            return None
        histories = _history(world, actor, bucket)
        if histories is None:
            return None
        if change.belief_id is None:
            bid = change._formation_id
            if bid in bucket or change.expected_revision_id is not None or change.status != "active":
                return None
            rows = []
        else:
            bid = change.belief_id
            if not _valid_required_string(bid) or bid not in histories:
                return None
            prior = histories[bid]
            if prior["current_revision_id"] != change.expected_revision_id:
                return None
            rows = prior["revisions"]

        try:
            at = world_minutes(world)
        except (TypeError, ValueError):
            return None
        revisions = {r["revision_id"]: r for item in histories.values() for r in item["revisions"]}
        proposed = {
            "sequence": 1 + max((r["sequence"] for r in revisions.values()), default=0),
            "at": at,
            "proposition": change.proposition, "value": change.value,
            "confidence": change.confidence, "status": change.status,
            "source_memory_ids": list(change.source_memory_ids),
            "source_revision_ids": list(change.source_revision_ids), "reason": change.reason,
        }
        if not _valid_state(proposed) or not _valid_references(world, actor, [proposed], revisions):
            return None
        if rows and all(rows[-1][k] == proposed[k] for k in _STATE):
            return {"outcome": "maintained", "belief_id": bid, "revision_id": rows[-1]["revision_id"]}
        rid = "R" + uuid4().hex
        if rid in revisions:
            return None
        candidate = {
            "schema_version": _SUBJECTIVE_VERSION, "kind": SUBJECTIVE, "actor_id": actor,
            "belief_id": bid, "current_revision_id": rid,
            "revisions": [*rows, {"revision_id": rid, **proposed}],
        }
        world.setdefault(ACTOR_BELIEFS_KEY, {}).setdefault(actor, {})[bid] = candidate
        return {"outcome": "updated" if rows else "created", "belief_id": bid, "revision_id": rid}


def get_actor_beliefs(
    world: dict | None,
    actor_id: str,
) -> dict:
    """Return a detached stable snapshot of valid actor Beliefs."""

    if not isinstance(world, dict) or not _valid_required_string(actor_id):
        return {}
    with world_lock:
        actors = world.get(ACTOR_BELIEFS_KEY)
        bucket = actors.get(actor_id) if isinstance(actors, dict) else None
        if not isinstance(bucket, dict):
            return {}
        valid = {
            bid: belief for bid, belief in bucket.items()
            if (_valid_required_string(bid) and _is_valid_belief(belief)
                and belief["belief_id"] == bid and belief["actor_id"] == actor_id)
        }
        for bid, item in (_history(world, actor_id, bucket) or {}).items():
            latest = item["revisions"][-1]
            if latest["status"] == "active":
                valid[bid] = {k: v for k, v in item.items() if k != "revisions"}
                valid[bid].update(latest)
        return deepcopy(valid)
