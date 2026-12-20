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
    def __init__(self, seal, request_id, quote, live=False):
        require(seal is _LEDGER_SEAL, "reservation_required")
        self._request_id = request_id
        self._quote = encoded(quote)
        self.live = live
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


def trial(data):
    grants = data.get("grants", [])
    if not grants:
        return dict(stage="disabled", remaining=0, used=0)
    grant = grants[-1]
    used = sum(r.get("grant") == len(grants) for r in data["requests"].values())
    remaining = None if grant["count"] is None else grant["count"] - used
    require(remaining is None or remaining >= 0)
    return dict(stage=grant["stage"], remaining=remaining, used=used)


def validate(data):
    version = integer(data["version"])
    require(version in (1, 2) and data["unit"] == "microyen")
    fields(data, ("version", "unit", "ledger_id", "generation", "last_utc", "stop", "charges", "requests",
                  *(("grants",) if version == 2 else ())))
    integer(data["generation"], 1)
    identifier(data["ledger_id"])
    require(data["stop"] in (None, "clock_rollback", "overrun", "conflicting_result",
                             "token_limit_exceeded", "price_mismatch"))
    last = timestamp(data["last_utc"])
    grants = data.get("grants", [])
    require(type(grants) is list and (version == 1 or grants))
    counts = [0] * len(grants)
    previous = None
    for grant in grants:
        fields(grant, ("stage", "count", "at"))
        stage, count = grant["stage"], grant["count"]
        require(timestamp(grant["at"]) <= last)
        require((stage == "first" and previous in (None, "first") and integer(count) == 1)
                or (stage == "limited" and previous in ("first", "limited") and 3 <= integer(count) <= 5)
                or (stage == "normal" and previous == "limited" and count is None))
        previous = stage
    require(type(data["charges"]) is dict and type(data["requests"]) is dict)
    for cid, charge in data["charges"].items():
        identifier(cid)
        fields(charge, ("amount", "at"))
        integer(charge["amount"], 1)
        require(timestamp(charge["at"]) <= last)
    for rid, r in data["requests"].items():
        identifier(rid)
        fields(r, ("launch", "at", "day", "month", "controller", "purpose", "actor", "action",
                   "quote", "reserved", "state", "amount", "result", "completed", "resolution",
                   *(("grant", "http", "measured") if "grant" in r else ())))
        if "grant" in r:
            index = integer(r["grant"], 1) - 1
            require(index < len(grants) and timestamp(grants[index]["at"]) <= timestamp(r["at"]))
            counts[index] += 1
            require(type(r["http"]) is list and len(r["http"]) <= 2)
            times = [timestamp(t) for t in r["http"]]
            require(times == sorted(times) and all(timestamp(r["at"]) <= t <= last for t in times))
            if r["measured"] is not None:
                require(times and integer(r["measured"], 1) <= r["quote"]["max_input"])
            else:
                require(len(times) < 2 and r["state"] != "settled")
        identifier(r["launch"])
        require(timestamp(r["at"]) <= last and buckets(r["at"]) == (r["day"], r["month"]))
        subject = (r["controller"], r["purpose"], r["actor"], r["action"])
        require(subject == ("Player", "dialogue", "刑事", "start_dialogue")
                or (subject == ("Player", "memory_belief", "刑事", "think")
                    and "grant" in r and grants[index]["stage"] == "normal"
                    and r["quote"]["model"] == "gpt-6.1-terra"))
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
            if result["reason"] == "price_mismatch":
                require(data["stop"] is not None)
                if result["usage"] is not None:
                    cost(r["quote"], result["usage"])  # Validate only. The tariff is unconfirmed.
        if r["state"] == "settled":
            require(result and result["reason"] == "ok" and result["model"] == r["quote"]["model"]
                    and result["tier"] == r["quote"]["tier"] and result["usage"] is not None
                    and r["amount"] == cost(r["quote"], result["usage"]))
        elif r["state"] == "cancelled":
            require(r["amount"] == 0 and result and result["reason"] == "unsent")
        elif r["state"] == "unknown":
            require(result and result["reason"] in ("communication_failure", "timeout",
                    "unknown_usage", "price_mismatch"))
            require(result["usage"] is None or result["reason"] == "price_mismatch")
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
    for i, grant in enumerate(grants):
        if grant["count"] is not None:
            require(counts[i] <= grant["count"] and (i == len(grants)-1 or counts[i] == grant["count"]))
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
            result.update(trial=trial(data), grants=data.get("grants", []))
            result["trial_stop"] = (None if result["trial"]["remaining"] != 0 else
                                    "trial_exhausted" if data.get("grants") else "not_authorized")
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

    def authorize(self, stage, count, reviewed_generation=None):
        """Only an explicit CLI operation upgrades v1. Remaining uses derive from durable rows."""
        with file_lock(self.flight_lock), file_lock(self.lock):
            data = self._read()
            require(not data["stop"] and not any(r["state"] in PENDING for r in data["requests"].values()),
                    "resolve_before_authorizing")
            current = trial(data)
            require(current["remaining"] == 0, "already_authorized")
            prior = current["stage"]
            if prior == "disabled":
                require(stage == "first", "first_required")
            else:
                require(reviewed_generation == data["generation"], "review_current_generation")
                settled = any(r.get("grant") == len(data["grants"]) and r["state"] == "settled"
                              for r in data["requests"].values())
                next_stage = {"first": "limited", "limited": "normal"}[prior]
                require(stage == prior or (settled and stage == next_stage), "review_trial_result")
            now = self._advance(data)
            data["version"] = 2
            data.setdefault("grants", []).append(dict(stage=stage, count=count, at=now))
            self._write(data)

    def reserve(self, request_id, q, config, per_minute, *, live=False, max_http=2, purpose="dialogue"):
        identifier(request_id)
        validate_quote(q)
        amount = cost(q)
        require(purpose in ("dialogue", "memory_belief"))
        if purpose == "memory_belief":
            require(live and q["model"] == "gpt-6.1-terra", "invalid_thought_quote")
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
            if purpose == "memory_belief":
                require(trial(data)["stage"] == "normal", "normal_required")
            if live:
                require(trial(data)["remaining"] != 0, "trial_exhausted" if data.get("grants") else "not_authorized")
                require(integer(max_http, 1) <= 2)
                self._http_limit(rows, now, per_minute, max_http)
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
                                    controller="Player", purpose=purpose, actor="刑事",
                                    action="think" if purpose == "memory_belief" else "start_dialogue",
                                    quote=q, reserved=amount, state="reserved", amount=None, result=None,
                                    completed=None, resolution=None)
            if live:
                rows[request_id].update(grant=len(data["grants"]), http=[], measured=None)
            self._write(data)
            return ReservationReceipt(_LEDGER_SEAL, request_id, q, live)

    @staticmethod
    def _http_limit(rows, now, per_minute, needed):
        cutoff = timestamp(now) - timedelta(minutes=1)
        # Count earlier calls from completion (a conservative upper bound on send time).
        used = sum(len(r.get("http", [])) for r in rows.values()
                   if not r["completed"] or timestamp(r["completed"]) > cutoff)
        if used + needed > min(6, integer(per_minute, 1)):
            raise LimitReached("minute_http_limit")

    def before_http(self, rid, q, config, per_minute, measured=None):
        """Called at the HTTP boundary under flight.lock, never hold ledger.lock over I/O."""
        with file_lock(self.lock):
            data = self._read()
            now = self._advance(data)
            rows = data["requests"]
            r = rows[rid]
            require(not data["stop"] and r["state"] == "reserved" and r["launch"] == self.launch
                    and r["quote"] == q and r["grant"] == len(data["grants"])
                    and buckets(now)[0] == r["day"] <= q["valid_until"], "reservation_changed")
            require(r["measured"] is None and len(r["http"]) <= int(measured is not None), "duplicate_http")
            if measured is not None:
                require(integer(measured, 1) <= q["max_input"], "input_limit")
            self._http_limit(rows, now, per_minute, 1)
            used = summary(data, now, self.launch)
            limits = config["limits_yen"]
            require(used["available"] >= 0 and r["reserved"] <= limits["request"] * UNIT
                    and all(sum(used[k].values()) <= limits[k] * UNIT for k in ("launch", "day", "month")),
                    "budget_changed")
            r["http"].append(now)
            r["measured"] = measured
            self._write(data)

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
                elif "grant" in r and result["usage"]["input"] != r["measured"]:
                    data["stop"] = "price_mismatch"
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
