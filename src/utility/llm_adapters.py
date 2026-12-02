"""Adapter boundary. Session 62-B-2a only constructs in-memory transports."""
from dataclasses import dataclass
from contextvars import ContextVar
from .llm_budget import ReservationReceipt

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
