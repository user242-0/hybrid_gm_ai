"""Policy and cost arithmetic. Amounts on disk are integer microyen."""
from datetime import date
from decimal import Decimal, ROUND_CEILING, localcontext
import json
from pathlib import Path
import re

CONFIG = Path(__file__).resolve().parents[2] / "llm_budget_config.yml"
UNIT = 1_000_000
CONTROLLERS = {"Player", "HUD_AUTO", "RC_AI", "RO"}
PURPOSES = {"dialogue", "memory_belief", "action_selection", "narrative"}
MODELS = {"gpt-6.2-sol", "gpt-6.1-terra"}
LIMITS = {"request", "launch", "day", "month", "initial_charge"}
RATE_KEYS = ("input", "cached", "written", "output")


class SafetyError(ValueError):
    """Reason codes only. Never include prompts or provider exception text."""


class LimitReached(SafetyError):
    pass


def require(condition, reason="invalid_data"):
    if not condition:
        raise SafetyError(reason)


def integer(value, minimum=0):
    require(type(value) is int and minimum <= value < 10**18)
    return value


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[\w.:-]{1,96}", value))
    return value


def fields(value, names):
    require(type(value) is dict and value.keys() == set(names))


def decimal_string(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,9})?", value))
    result = Decimal(value)
    require(result > 0)
    return result


def strict_read(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "duplicate_key")
            result[key] = value
        return result

    def reject(_):
        raise SafetyError("non_integer_json_number")

    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique,
                          parse_float=reject, parse_constant=reject)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise SafetyError("unreadable_data") from exc


def validate_quote(q):
    fields(q, ("version", "model", "tier", "rates", "yen_per_usd", "cost_factor",
               "margin", "max_input", "max_output", "valid_until"))
    identifier(q["version"])
    require(q["model"] in MODELS and q["tier"] == "default")
    require(date.fromisoformat(q["valid_until"]).isoformat() == q["valid_until"])
    fields(q["rates"], RATE_KEYS)
    for rate in q["rates"].values():
        decimal_string(rate)
    decimal_string(q["yen_per_usd"])
    for key in ("cost_factor", "margin"):
        require(decimal_string(q[key]) >= 1)
    for key in ("max_input", "max_output"):
        require(integer(q[key], 1) <= 100_000)


def quote(config, purpose):
    pricing = config["pricing"]
    model = config["models"][purpose]
    q = {k: v for k, v in pricing.items() if k != "rates"}
    q.update(model=model, rates=pricing["rates"][model].copy(),
             max_input=config["request"]["max_input"], max_output=config["request"]["max_output"])
    validate_quote(q)
    return q


def read_config(path=CONFIG):
    c = strict_read(path)
    fields(c, ("version", "limits_yen", "unknown_cost_policy", "matrix", "models", "pricing", "request"))
    require(integer(c["version"]) == 1)
    fields(c["limits_yen"], LIMITS)
    for value in c["limits_yen"].values():
        integer(integer(value) * UNIT)
    require(c["unknown_cost_policy"] in ("block", "reserve_and_continue"))
    fields(c["matrix"], CONTROLLERS)
    for row in c["matrix"].values():
        require(type(row) is dict and row.keys() <= PURPOSES)
        for rule in row.values():
            filters = {"include_actors", "exclude_actors", "include_actions", "exclude_actions"}
            require(type(rule) is dict and rule.keys() <= filters | {"enabled"}
                    and type(rule.get("enabled")) is bool)
            for key in rule.keys() & filters:
                values = rule[key]
                require(type(values) is list)
                for value in values:
                    identifier(value)
                    # Known subjects/actions of the 2a protocol.
                    allowed = {"刑事", "愉快犯"} if key.endswith("actors") else {"start_dialogue", "think"}
                    require(value in allowed, "unknown_filter_id")
                require(len(set(values)) == len(values))
    fields(c["models"], ("dialogue", "memory_belief"))
    fields(c["pricing"], ("version", "valid_until", "tier", "yen_per_usd", "cost_factor", "margin", "rates"))
    require(type(c["pricing"]["rates"]) is dict and c["pricing"]["rates"].keys() <= MODELS)
    fields(c["request"], ("max_input", "max_output", "timeout_seconds", "reasoning"))
    require(integer(c["request"]["timeout_seconds"], 1) <= 120
            and c["request"]["reasoning"] in ("low", "medium", "high"))
    for rates in c["pricing"]["rates"].values():
        fields(rates, RATE_KEYS)
        for rate in rates.values():
            decimal_string(rate)
    for purpose, model in c["models"].items():
        require(model in MODELS and model in c["pricing"]["rates"])
        quote(c, purpose)
    return c


def permitted(config, controller, purpose, actor, action):
    if (controller, purpose, actor, action) not in (
            ("Player", "dialogue", "刑事", "start_dialogue"),
            ("Player", "memory_belief", "刑事", "think")):
        return False
    rule = config["matrix"][controller].get(purpose, {})
    if not rule.get("enabled"):
        return False
    for key, value in (("actors", actor), ("actions", action)):
        if value in rule.get("exclude_" + key, []):
            return False
        if "include_" + key in rule and value not in rule["include_" + key]:
            return False
    return True


def live_config(directory, today, *, purpose="dialogue", confirmed=None):
    """Shared limits/matrix, separate dated live quote. Never inherit the offline tariff."""
    c = read_config(directory / CONFIG.name)
    require(purpose in ("dialogue", "memory_belief"))
    thinking = purpose == "memory_belief"
    live = strict_read(directory / ("llm_reflection.yml" if thinking else "llm_live.yml"))
    fields(live, ("provider", "measure_input", "confirmed_version", "checked_on", "source",
                  "model", "pricing", "request"))
    require(live["provider"] == "openai" and live["model"] == (
            "gpt-6.1-terra" if thinking else "gpt-6.2-sol")
            and c["models"][purpose] == live["model"], "unsupported_provider_or_model")
    require(type(live["measure_input"]) is bool)
    require(live["source"] == "https://developers.openai.com/api/docs/pricing")
    pricing = live["pricing"]
    fields(pricing, ("version", "valid_until", "tier", "yen_per_usd", "cost_factor", "margin", "rates"))
    checked = date.fromisoformat(live["checked_on"])
    expires = date.fromisoformat(pricing["valid_until"])
    require(checked <= today <= expires and (expires-checked).days <= 7, "expired_price")
    require(pricing["version"] == "live-" + checked.isoformat(), "verify_live_prices_and_conversion")
    if thinking:
        # Each click confirms the entire displayed tariff. No persistent approval.
        require(live["confirmed_version"] is None and confirmed == live, "review_thought_quote")
    else:
        require(live["confirmed_version"] == pricing["version"], "verify_live_prices_and_conversion")
    fields(pricing["rates"], (live["model"],))
    request = live["request"]
    fields(request, ("max_input", "max_output", "timeout_seconds", "reasoning"))
    require(integer(request["max_input"], 1) <= 4000 and integer(request["max_output"], 1) <= 1024
            and integer(request["timeout_seconds"], 1) <= 120 and request["reasoning"] == "low")
    require(c["unknown_cost_policy"] == "block", "live_requires_block")
    c.update(pricing=pricing, request=request, provider=live["provider"], measure_input=live["measure_input"])
    quote(c, purpose)
    return c


def cost(q, usage=None):
    """Rates are USD per million tokens. The 1M divisor cancels the microyen unit."""
    inp, read, write, out = (decimal_string(q["rates"][key]) for key in RATE_KEYS)
    with localcontext() as ctx:
        ctx.prec = 90
        if usage is None:
            subtotal = q["max_input"] * max(inp, read, write) + q["max_output"] * out
            subtotal *= decimal_string(q["margin"])
        else:
            fields(usage, ("input", "cached", "written", "output", "reasoning"))
            for count in usage.values():
                integer(count)
            normal = usage["input"] - usage["cached"] - usage["written"]
            require(normal >= 0 and usage["reasoning"] <= usage["output"], "invalid_usage")
            subtotal = normal * inp + usage["cached"] * read + usage["written"] * write + usage["output"] * out
        amount = subtotal * decimal_string(q["yen_per_usd"]) * decimal_string(q["cost_factor"])
        return int(amount.to_integral_value(rounding=ROUND_CEILING))
