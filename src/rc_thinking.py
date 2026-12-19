"""One explicit, offline thought. Only a completed batch becomes visible."""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass

from src.rc_belief import ACTOR_BELIEFS_KEY, apply_subjective_belief
from src.rc_interpretation import _proposal, _reflection
from src.world_access import serialized, world_minutes

THINK_MINUTES = 5
MAX_PROPOSALS = 5


@dataclass(frozen=True)
class ThoughtResult:
    reason: str | None = None
    changes: tuple[dict, ...] = ()
    maintained: int = 0


def _state(row):
    return (row["proposition"].strip(), row["value"], row["confidence"], row["status"])


def _stage(world, actor, data, handles, reply, finish):
    """Validate on an isolated actor bucket. Every reference must predate this batch."""
    if not isinstance(reply, dict) or set(reply) != {"proposals"}:
        return None
    proposals = reply["proposals"]
    if not isinstance(proposals, list) or len(proposals) > MAX_PROPOSALS:
        return None
    bucket = deepcopy(world.get(ACTOR_BELIEFS_KEY, {}).get(actor, {}))
    staged = {**world, "t_min": finish, ACTOR_BELIEFS_KEY: {actor: bucket}}
    beliefs = data["beliefs"]
    previous = {r["revision_id"] for b in beliefs.values() for r in b["revisions"]}
    known = {_state(b["revisions"][-1]) for b in beliefs.values()}
    # A confidence change to an existing judgment needs its explicit version.
    judgments = {(text, value, status) for text, value, _, status in known}
    targets = set()
    changes = []
    for row in proposals:
        if not isinstance(row, dict):
            return None
        change = _proposal(actor, row, handles, beliefs)
        if change is None or any(not isinstance(r, str) or r not in previous
                                 for r in change.source_revision_ids):
            return None
        if change.belief_id is not None:
            if change.belief_id in targets:
                return None
            targets.add(change.belief_id)
        result = apply_subjective_belief(staged, change)
        if result is None:
            return None
        if change.belief_id is None:
            # Compare validated states only. A duplicate must not bypass validation.
            key = _state(row)
            if key in known:
                del bucket[result["belief_id"]]
                continue
            judgment = (key[0], key[1], key[3])
            if judgment in judgments:
                return None
            judgments.add(judgment)
            known.add(key)
        if result["outcome"] != "maintained":
            changes.append(result)
    return bucket, ThoughtResult(changes=tuple(changes), maintained=len(proposals) - len(changes))


@serialized
def think(world: dict, actor: str, *, mock: Callable[[dict], dict],
          advance: Callable[[int], None], is_current: Callable[[], bool]) -> ThoughtResult:
    """The caller owns the clock. This lock is for synchronous local doubles only."""
    start = world_minutes(world)
    if type(start) is not int or start < 0:
        return ThoughtResult("invalid_clock")
    owners = world.get(ACTOR_BELIEFS_KEY, {})
    if not isinstance(owners, dict) or not isinstance(owners.get(actor, {}), dict):
        return ThoughtResult("invalid_beliefs")
    original = deepcopy(owners.get(actor, {}))
    data, handles = _reflection(world, actor)
    request = deepcopy(data)
    request["instruction"] += (
        f" proposals に0〜{MAX_PROPOSALS}件をまとめてください。件数を満たす必要はありません。"
        "同じ認識への変更は一度まで。根拠には今回提示した経験と過去の認識だけを使えます。"
    )
    try:
        reply = mock(request)
    except Exception:
        return ThoughtResult("mock_failed")

    def current(at):
        actors = world.get(ACTOR_BELIEFS_KEY, {})
        return (is_current() and world_minutes(world) == at
                and isinstance(actors, dict) and actors.get(actor, {}) == original
                and _reflection(world, actor) == (data, handles))

    if not current(start):
        return ThoughtResult("stale_thought")
    finish = start + THINK_MINUTES
    staged = _stage(world, actor, data, handles, reply, finish)
    if staged is None:
        return ThoughtResult("invalid_proposals")
    bucket, result = staged
    advance(THINK_MINUTES)
    if not current(finish):
        return ThoughtResult("stale_thought")
    if result.changes:
        world.setdefault(ACTOR_BELIEFS_KEY, {})[actor] = bucket
    return result
