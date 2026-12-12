"""Shared lock and read-only time for dialogue, Save/Load and belief changes."""
from functools import wraps
from threading import RLock


world_lock = RLock()


def serialized(function):
    @wraps(function)
    def run(*args, **kwargs):
        with world_lock:
            return function(*args, **kwargs)
    return run


def world_minutes(world: dict) -> int:
    """Read the ActionPipeline clock without advancing or normalizing the world."""
    if world.get("t_min") is not None:
        return world["t_min"]
    clock = world.get("clock")
    if isinstance(clock, dict) and all(k in clock for k in ("day", "hour", "minute")):
        return (clock["day"] - 1) * 1440 + clock["hour"] * 60 + clock["minute"]
    return world.get("clock_min", 0)
