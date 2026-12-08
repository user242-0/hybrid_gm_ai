"""Local replies, offline SDK fixtures and the restricted Responses transport."""
import json
import logging
import os
import re
from dataclasses import dataclass
from contextvars import ContextVar
from .llm_budget import ReservationReceipt
from .llm_policy import SafetyError, integer, require

_delivery = ContextVar("reserved_delivery", default=None)


def stub_reply(profile, text):
    return next((reply for reply in profile["replies"] if any(k in text for k in reply["keywords"])),
                {"text": profile["unknown"]})


@dataclass(frozen=True)
class Response:
    text: str = ""
    model: str | None = None
    tier: str | None = None
    usage: dict | None = None
    provider_id: str | None = None
    reason: str = "ok"
    detail: str = ""


def _consume(adapter, turn, permit, quote):
    active = _delivery.get()
    if (type(permit) is not ReservationReceipt or not active or active[0] is not adapter
            or active[1] is not turn or active[2] is not permit):
        raise PermissionError("invalid_send_permit")
    permit.consume(turn.request_id, quote)
    _delivery.set(None)


class MockAdapter:
    """Explicitly injected by offline tests, never selected by configuration."""
    def __init__(self, responder):
        self.responder = responder
        self.calls = 0

    def send(self, permit, turn, quote, options):
        _consume(self, turn, permit, quote)
        self.calls += 1
        return self.responder(turn, quote, options)


class OpenAIAdapter:
    """Exercise the installed Responses SDK with an in-memory HTTP handler only."""
    def __init__(self, mock_handler):
        self._mock_handler = mock_handler

    def send(self, permit, turn, quote, options):
        _consume(self, turn, permit, quote)
        try:
            import httpx2
            from openai import OpenAI
            transport = httpx2.MockTransport(self._mock_handler)
            http = httpx2.Client(transport=transport, follow_redirects=False, trust_env=False)
            client = OpenAI(api_key="offline-fixture", admin_api_key="", organization="", project="",
                            webhook_secret="", base_url="https://mock.invalid/v1", http_client=http,
                            max_retries=0, timeout=options["timeout_seconds"])
        except Exception:
            return Response(reason="unsent")
        with client:
            response = client.responses.create(
                model=quote["model"], input=turn.prompt, service_tier="default",
                reasoning={"effort": options["reasoning"]}, max_output_tokens=quote["max_output"],
                tools=[], tool_choice="none", store=False, stream=False, background=False,
                prompt_cache_options={"mode": "explicit", "ttl": "30m"},
            )
            usage = None
            if response.usage:
                u = response.usage
                if (u.input_tokens_details and u.output_tokens_details and type(u.input_tokens) is int
                        and type(u.output_tokens) is int and u.total_tokens == u.input_tokens + u.output_tokens):
                    usage = dict(input=u.input_tokens, output=u.output_tokens,
                                 cached=u.input_tokens_details.cached_tokens,
                                 written=u.input_tokens_details.cache_write_tokens,
                                 reasoning=u.output_tokens_details.reasoning_tokens)
            text = response.output_text if response.status == "completed" else ""
            return Response(text, response.model, response.service_tier, usage,
                            getattr(response, "_request_id", None))


def _credentials():
    key = os.environ.get("GM_AI_OPENAI_API_KEY", "")
    project = os.environ.get("GM_AI_OPENAI_PROJECT", "")
    require(re.fullmatch(r"sk-proj-[A-Za-z0-9_-]+", key)
            and re.fullmatch(r"proj_[A-Za-z0-9_-]+", project), "dedicated_credentials_required")
    require(not os.environ.get("OPENAI_CUSTOM_HEADERS") and not os.environ.get("OPENAI_LOG"),
            "conflicting_sdk_environment")
    require(not any(logging.getLogger(name).isEnabledFor(logging.DEBUG)
                    for name in ("openai._base_client", "httpx2", "httpcore")), "disable_sdk_debug_logging")
    return key, project


def _live_response(raw, key):
    # Inspect wire types before SDK coercion. An incomplete answer can still be billable.
    data = raw.json()
    provider_id = raw.headers.get("x-request-id")
    if key in (provider_id or ""):
        provider_id = None
    model, tier = data.get("model"), data.get("service_tier")
    if key in str(model) or key in str(tier):
        return Response(reason="unknown_usage")
    usage = None
    try:
        u = data["usage"]
        inp, out = integer(u["input_tokens"]), integer(u["output_tokens"])
        details = u["input_tokens_details"]
        require(integer(u["total_tokens"]) == inp + out)
        written = integer(details["cache_write_tokens"])
        split = details.get("cache_write_tokens_details")
        if written or split is not None:
            require(integer(split["ttl_30m_tokens"]) == written and integer(split["ttl_12h_tokens"]) == 0)
        usage = dict(input=inp, output=out, cached=integer(details["cached_tokens"]),
                     written=written,
                     reasoning=integer(u["output_tokens_details"]["reasoning_tokens"]))
    except (KeyError, TypeError, ValueError):
        pass
    text = ""
    if data.get("status") == "completed":
        try:
            text = "".join(part["text"] for item in data["output"]
                           if item["type"] == "message" and item["role"] == "assistant"
                           for part in item["content"] if part["type"] == "output_text")
        except (KeyError, TypeError):
            text = ""
    return Response("" if key in text else text, model, tier, usage, provider_id)


def live_adapter(config, before_http):
    """A provider must supply its own verified input bound before any paid request."""
    require(config["provider"] == "openai", "unsupported_provider")
    require(config["measure_input"] is True, "no_verified_input_bound")
    return LiveResponses(before_http)


class LiveResponses:
    """No public raw send method. Both HTTP operations need the active delivery and durable checks."""
    origin = "openai"
    max_http = 2

    def __init__(self, before_http):
        self.before_http = before_http
        self.credentials = _credentials()

    def send(self, permit, turn, quote, options):
        _consume(self, turn, permit, quote)
        require(permit.live, "live_reservation_required")
        key, project = self.credentials
        paid_started = False
        measured = None
        attempts = 0
        denial = ""
        base = "https://api.openai.com/v1"
        common = dict(**json.loads(turn.prompt), model=quote["model"], tools=[], tool_choice="none",
                      reasoning={"effort": options["reasoning"]}, truncation="disabled")
        generation = dict(common, max_output_tokens=quote["max_output"], service_tier=quote["tier"],
                          store=False, stream=False, background=False,
                          prompt_cache_options={"mode": "explicit", "ttl": "30m"})
        frozen = [json.dumps(body, sort_keys=True) for body in (common, generation)]

        def check(request):
            nonlocal paid_started, attempts, denial
            paid = measured is not None
            path = "/responses" if paid else "/responses/input_tokens"
            try:
                if request.headers.get("OpenAI-Organization") == "":
                    del request.headers["OpenAI-Organization"]
                require(attempts == int(paid) and request.method == "POST"
                        and str(request.url) == base + path
                        and request.headers.get("authorization") == "Bearer " + key
                        and request.headers.get("OpenAI-Project") == project
                        and json.dumps(json.loads(request.content), sort_keys=True) == frozen[int(paid)]
                        and _credentials() == self.credentials, "request_changed")
                self.before_http(measured)
                attempts += 1
                paid_started = paid
            except SafetyError as exc:
                denial = str(exc)
                raise

        try:
            import httpx2
            from openai import OpenAI
            with httpx2.Client(follow_redirects=False, trust_env=False, event_hooks={"request": [check]}) as http:
                client = OpenAI(api_key=key, project=project, organization="", admin_api_key="",
                                webhook_secret="", base_url=base, max_retries=0,
                                timeout=options["timeout_seconds"], http_client=http)
                raw = client.responses.input_tokens.with_raw_response.count(**common).http_response
                counts = raw.json()
                require(counts.get("object") == "response.input_tokens", "invalid_count")
                measured = integer(counts["input_tokens"], 1)
                require(measured <= quote["max_input"], "input_limit")
                raw = client.responses.with_raw_response.create(**generation).http_response
                return _live_response(raw, key)
        except Exception as exc:
            # The count endpoint is free. Only the generation boundary can incur inference cost.
            if paid_started:
                return Response(reason="communication_failure")
            return Response(reason="unsent", detail=denial or (
                str(exc) if type(exc) is SafetyError else "measurement_failed"))
