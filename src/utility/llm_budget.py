"""Single-user budget ledger, independent of games, jobs and checkouts."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from uuid import uuid4

from .llm_policy import (UNIT, LimitReached, SafetyError, cost, fields,
                         identifier, integer, require, strict_read, validate_quote)

JST = timezone(timedelta(hours=9))
PENDING = {"reserved", "unknown"}
LAUNCH_ID = uuid4().hex
_LEDGER_SEAL = object()


class ReservationReceipt:
    """Process-local, single-use proof of a committed reservation."""
    def __init__(self, seal, request_id, quote):
        require(seal is _LEDGER_SEAL, "reservation_required")
        self._request_id = request_id
        self._quote = encoded(quote)
        self._lock = Lock()

    def consume(self, request_id, quote):
        with self._lock:
            require(self._request_id == request_id and self._quote == encoded(quote),
                    "invalid_reservation_receipt")
            self._request_id = None


def production_directory():
    raw = os.environ.get("LOCALAPPDATA")
    require(raw and Path(raw).is_absolute() and not raw.startswith("\\\\"), "no_local_budget_path")
    directory = (Path(raw) / "hybrid_gm_ai" / "llm").resolve()
    if os.name == "nt":
        from ctypes import windll
        # DRIVE_FIXED. Mapped network drives do not have the tested locking contract.
        require(windll.kernel32.GetDriveTypeW(directory.anchor) == 3, "local_fixed_disk_required")
    return directory


def timestamp(value):
    dt = datetime.fromisoformat(value)
    require(dt.utcoffset() == timedelta(0), "invalid_utc")
    return dt


def buckets(value):
    day = timestamp(value).astimezone(JST).date().isoformat()
    return day, day[:7]


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode("utf-8")


def atomic_write(path, raw):
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            name.unlink(missing_ok=True)
            raise
    try:
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


@contextmanager
def file_lock(path, create=False):
    """Lock a stable byte range. Never unlink or replace a lock file."""
    with path.open("a+b" if create else "r+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise SafetyError("lock_busy") from exc
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise SafetyError("lock_busy") from exc
        yield  # close releases even after exceptions or process death


def totals(records):
    return {"settled": sum(r["amount"] or 0 for r in records),
            "pending": sum(r["reserved"] for r in records if r["state"] in PENDING)}


def summary(data, now, launch):
    day, month = buckets(now)
    rows = list(data["requests"].values())
    result = totals(rows)
    result["charged"] = sum(c["amount"] for c in data["charges"].values())
    result["available"] = result["charged"] - result["settled"] - result["pending"]
    for key, value in (("launch", launch), ("day", day), ("month", month)):
        result[key] = totals([r for r in rows if r[key] == value])
    launches = {}
    for r in rows:
        entry = launches.setdefault(r["launch"], {"settled": 0, "pending": 0})
        if r["state"] in PENDING:
            entry["pending"] += r["reserved"]
        else:
            entry["settled"] += r["amount"]
    result["launches"] = launches
    return result


def validate(data):
    fields(data, ("version", "unit", "ledger_id", "generation", "last_utc", "stop", "charges", "requests"))
    require(integer(data["version"]) == 1 and data["unit"] == "microyen")
    integer(data["generation"], 1)
    identifier(data["ledger_id"])
    require(data["stop"] in (None, "clock_rollback", "overrun", "conflicting_result",
                             "token_limit_exceeded", "price_mismatch"))
    last = timestamp(data["last_utc"])
    require(type(data["charges"]) is dict and type(data["requests"]) is dict)
    for cid, charge in data["charges"].items():
        identifier(cid)
        fields(charge, ("amount", "at"))
        integer(charge["amount"], 1)
        require(timestamp(charge["at"]) <= last)
    for rid, r in data["requests"].items():
        identifier(rid)
        fields(r, ("launch", "at", "day", "month", "controller", "purpose", "actor", "action",
                   "quote", "reserved", "state", "amount", "result", "completed", "resolution"))
        identifier(r["launch"])
        require(timestamp(r["at"]) <= last and buckets(r["at"]) == (r["day"], r["month"]))
        require((r["controller"], r["purpose"], r["actor"], r["action"])
                == ("Player", "dialogue", "刑事", "start_dialogue"))
        validate_quote(r["quote"])
        require(integer(r["reserved"], 1) == cost(r["quote"]))
        require(r["state"] in ("reserved", "unknown", "settled", "resolved", "cancelled"))
        if r["state"] == "reserved":
            require(all(r[k] is None for k in ("amount", "result", "completed", "resolution")))
            continue
        require(timestamp(r["at"]) <= timestamp(r["completed"]) <= last)
        if r["state"] == "unknown":
            require(r["amount"] is None)
        else:
            integer(r["amount"])
        result = r["result"]
        if result is not None:
            fields(result, ("reason", "provider_id", "model", "usage", "tier"))
            for key in ("reason", "provider_id", "model", "tier"):
                if result[key] is not None:
                    identifier(result[key])
        if r["state"] == "settled":
            require(result and result["reason"] == "ok" and result["model"] == r["quote"]["model"]
                    and result["tier"] == r["quote"]["tier"] and result["usage"] is not None
                    and r["amount"] == cost(r["quote"], result["usage"]))
        elif r["state"] == "cancelled":
            require(r["amount"] == 0 and result and result["reason"] == "unsent")
        elif r["state"] == "unknown":
            require(result and result["reason"] in ("communication_failure", "timeout",
                    "unknown_usage", "price_mismatch") and result["usage"] is None)
        if r["state"] == "resolved":
            fields(r["resolution"], ("method", "at", "amount"))
            require(r["resolution"]["method"] in ("provider_verified", "full_reserve")
                    and r["resolution"]["at"] == r["completed"]
                    and integer(r["resolution"]["amount"]) == r["amount"])
            if r["resolution"]["method"] == "full_reserve":
                require(r["amount"] == r["reserved"])
        else:
            require(r["resolution"] is None)
        if r["amount"] is not None and r["amount"] > r["reserved"]:
            require(data["stop"] is not None)
    require(sum(r["state"] == "reserved" for r in data["requests"].values()) <= 1)
    available = (sum(c["amount"] for c in data["charges"].values())
                 - sum(r["reserved"] if r["state"] in PENDING else r["amount"]
                       for r in data["requests"].values()))
    require(available >= 0 or data["stop"] is not None)


class Ledger:
    def __init__(self, directory, clock=None, launch=None):
        self.directory = Path(directory)
        self.path = self.directory / "llm_budget_ledger.yml"
        self.marker = self.directory / "ledger.identity"
        self.lock = self.directory / "ledger.lock"
        self.flight_lock = self.directory / "flight.lock"
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.launch = launch or LAUNCH_ID

    def now(self):
        dt = self.clock()
        require(dt.tzinfo is not None)
        return dt.astimezone(timezone.utc).isoformat()

    def _write(self, data):
        data["generation"] += 1
        validate(data)
        raw = encoded(data)
        mark = {"id": data["ledger_id"], "generation": data["generation"],
                "sha256": hashlib.sha256(raw).hexdigest()}
        atomic_write(self.path, raw)
        atomic_write(self.marker, encoded(mark))
        self._read()  # both records must agree before dispatch

    def _read(self):
        require(self.flight_lock.is_file(), "incomplete_ledger")
        mark = strict_read(self.marker)
        data = strict_read(self.path)
        validate(data)
        fields(mark, ("id", "generation", "sha256"))
        require(mark["id"] == data["ledger_id"]
                and integer(mark["generation"]) == data["generation"]
                and mark["sha256"] == hashlib.sha256(encoded(data)).hexdigest(), "ledger_mismatch")
        return data

    def initialize(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        with file_lock(self.lock, create=True):
            require(not any(p.exists() for p in (self.marker, self.path, self.flight_lock)), "already_initialized")
            self.flight_lock.touch(exist_ok=False)
            self._write(dict(version=1, unit="microyen", ledger_id=uuid4().hex, generation=0,
                             last_utc=self.now(), stop=None, charges={}, requests={}))

    def _advance(self, data):
        now = self.now()
        if timestamp(now) < timestamp(data["last_utc"]):
            data["stop"] = "clock_rollback"
            self._write(data)
            raise SafetyError("clock_rollback")
        data["last_utc"] = now
        return now

    def charge(self, charge_id, amount):
        identifier(charge_id)
        integer(amount, 1)
        with file_lock(self.lock):
            data = self._read()
            existing = data["charges"].get(charge_id)
            if existing:
                require(existing["amount"] == amount, "charge_conflict")
                return
            data["charges"][charge_id] = {"amount": amount, "at": self._advance(data)}
            self._write(data)

    def status(self, config):
        with file_lock(self.lock):
            data = self._read()
            now = self.now()
            result = summary(data, now, self.launch)
            rows = data["requests"]
            result.update(unit=data["unit"], ledger_id=data["ledger_id"], generation=data["generation"],
                          limits_yen=config["limits_yen"], requests=rows,
                          unknown_cost_policy=config["unknown_cost_policy"], stop=data["stop"])
            if timestamp(now) < timestamp(data["last_utc"]):
                result["stop"] = "clock_rollback"
            elif not result["stop"] and any(r["state"] == "reserved" for r in rows.values()):
                try:
                    with file_lock(self.flight_lock):
                        result["stop"] = "interrupted_reservation"
                except SafetyError:
                    result["stop"] = "in_flight"
            elif not result["stop"] and result["pending"] and config["unknown_cost_policy"] == "block":
                result["stop"] = "unknown_cost"
            if not result["stop"] and result["available"] <= 0:
                result["stop"] = "balance_limit"
            if not result["stop"]:
                for key in ("launch", "day", "month"):
                    if sum(result[key].values()) >= config["limits_yen"][key] * UNIT:
                        result["stop"] = key + "_limit"
                        break
            return result

    def reserve(self, request_id, q, config, per_minute):
        identifier(request_id)
        validate_quote(q)
        amount = cost(q)
        with file_lock(self.lock):
            data = self._read()
            now = self._advance(data)
            day, month = buckets(now)
            require(day <= q["valid_until"], "expired_price")
            require(not data["stop"], data["stop"])
            rows = data["requests"]
            require(request_id not in rows, "duplicate_request")
            require(not any(r["state"] == "reserved" for r in rows.values()), "in_flight_or_interrupted")
            if config["unknown_cost_policy"] == "block":
                require(not any(r["state"] == "unknown" for r in rows.values()), "unknown_cost")
            cutoff = timestamp(now) - timedelta(minutes=1)
            if sum(timestamp(r["at"]) > cutoff for r in rows.values()) >= integer(per_minute, 1):
                raise LimitReached("minute_limit")
            used = summary(data, now, self.launch)
            limits = config["limits_yen"]
            if amount > limits["request"] * UNIT or amount > used["available"]:
                raise LimitReached("request_or_balance_limit")
            for key in ("launch", "day", "month"):
                if sum(used[key].values()) + amount > limits[key] * UNIT:
                    raise LimitReached(key + "_limit")
            rows[request_id] = dict(launch=self.launch, at=now, day=day, month=month,
                                    controller="Player", purpose="dialogue", actor="刑事", action="start_dialogue",
                                    quote=q, reserved=amount, state="reserved", amount=None, result=None,
                                    completed=None, resolution=None)
            self._write(data)
            return ReservationReceipt(_LEDGER_SEAL, request_id, q)

    def finish(self, rid, result):
        with file_lock(self.lock):
            data = self._read()
            r = data["requests"][rid]
            if r["state"] != "reserved":
                if r["result"] == result:
                    return data["stop"]
                data["stop"] = "conflicting_result"
                self._write(data)
                raise SafetyError("conflicting_result")
            now = self._advance(data)
            q = r["quote"]
            if result["reason"] == "ok":
                amount = cost(q, result["usage"])
                r.update(amount=amount, state="settled")
                if amount > r["reserved"]:
                    data["stop"] = "overrun"
                elif result["usage"]["input"] > q["max_input"] or result["usage"]["output"] > q["max_output"]:
                    data["stop"] = "token_limit_exceeded"
            elif result["reason"] == "unsent":
                r.update(amount=0, state="cancelled")
            else:
                r["state"] = "unknown"
                if result["reason"] == "price_mismatch":
                    data["stop"] = "price_mismatch"
            r.update(result=result, completed=now)
            self._write(data)
            return data["stop"]

    def resolve(self, rid, verified_amount=None):
        # An operator cannot resolve a reservation while the sender is alive.
        with file_lock(self.flight_lock), file_lock(self.lock):
            data = self._read()
            r = data["requests"].get(rid)
            require(r and r["state"] in PENDING, "not_unsettled")
            now = self._advance(data)
            amount = r["reserved"] if verified_amount is None else integer(verified_amount)
            method = "full_reserve" if verified_amount is None else "provider_verified"
            r.update(state="resolved", completed=now, amount=amount,
                     resolution=dict(method=method, at=now, amount=amount))
            if amount > r["reserved"]:
                data["stop"] = "overrun"
            self._write(data)
