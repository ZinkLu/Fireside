"""Process-local routing guards for the two live eval arms. The CLI runs one arm at a time."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from unittest.mock import patch

import httpx2
import yaml

LUNA = "openai:gpt-6-luna"
SOL = "openai:gpt-6.1-sol"
STUB = "eval:continue_queue"


@contextmanager
def subscription(receipts: Path):
    """Only the ChatGPT login enters the disposable CLI home. Never copy the user's configuration or history."""
    source = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json"
    auth = json.loads(source.read_bytes())
    if auth.get("auth_mode") != "chatgpt" or auth.get("OPENAI_API_KEY") or not auth.get("tokens"):
        raise ValueError("The sol arm requires a Codex ChatGPT login")
    home = Path(tempfile.mkdtemp(dir="/tmp", prefix="fireside-sol-"))
    try:
        target = home / "auth.json"
        with open(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
            json.dump(auth, f)
        (home / "config.toml").write_text('cli_auth_credentials_store = "file"\n')
        with patch.dict(os.environ, CODEX_HOME=str(home)):
            yield
    finally:
        try:
            files = [p for p in home.rglob("*") if not p.is_symlink() and p.is_file()]
            if files:
                subprocess.run(["shred", "-u", "--", *files], check=True)
        finally:
            shutil.rmtree(home)
        with receipts.open("a") as f:
            print(
                json.dumps(
                    {
                        "home": str(home),
                        "mode": "0700",
                        "auth_mode": "0600",
                        "shredded": len(files),
                        "deleted": not home.exists(),
                    }
                ),
                file=f,
            )


class Budget:
    """Micro-USD. Reserve the full Luna input and output limits per wire attempt, even a retry.

    An incomplete response keeps its reservation. Round each charge up. The ledger stays outside all game homes,
    including checkpoint copies. A later invocation in this output directory inherits outstanding charges.
    """

    cap = 800_000
    reserve = 180_000  # 922k input at up to $0.125/M and 128k output at $0.50/M

    def __init__(self, ledger: Path):
        self.ledger = ledger
        self.balance = 0
        if ledger.exists():
            for line in ledger.read_text().splitlines():
                self.balance = json.loads(line)["balance"]
        self.pending = set()

    def _post(self, delta: int, **fields):
        balance = self.balance + delta
        if not 0 <= balance <= self.cap:
            raise ValueError("Luna reservation exceeds the $0.80 direct budget")
        with self.ledger.open("a") as f:
            print(json.dumps({"balance": balance, **fields}), file=f, flush=True)
        self.balance = balance

    def request(self, meter, url, body):
        if str(url) != "https://api.openai.com/v1/responses" or body.get("model") != "gpt-6-luna":
            raise ValueError("Refusing a non-Luna wire request")
        spec = meter.spec
        if (spec.id, spec.api_model, spec.price_in, spec.price_out) != (LUNA, "gpt-6-luna", 100_000, 500_000):
            raise ValueError("Unexpected Luna metering model or prices")
        self._post(self.reserve, reserve=self.reserve, model=body["model"])
        self.pending.add(id(meter))

    def settle(self, meter, usage):
        if id(meter) not in self.pending or meter.spec.id != LUNA or not usage.input_tokens:
            raise ValueError("Missing Luna reservation or metering")
        cached = usage.cache_read_tokens or 0
        # Use the bundled price schedule, rounding up before releasing the reservation.
        cost = ((usage.input_tokens - cached) * 10 + cached + usage.output_tokens * 50 + 99) // 100
        self.pending.remove(id(meter))
        self._post(
            cost - self.reserve, cost=cost, cached=cached, tokens_in=usage.input_tokens, tokens_out=usage.output_tokens
        )


def _openai_key(secrets: Path | None):
    if secrets is None:
        return None
    try:
        data = yaml.safe_load(secrets.read_bytes()) or {}
        key = (data.get("providers") or {}).get("openai")
    except (yaml.YAMLError, AttributeError):
        raise ValueError("Invalid provider secrets file") from None
    return key.strip() if isinstance(key, str) else None


async def _continue_queue(gateway, purpose, request, *, ctx):
    from fireside_models.llm import DecisionAnswer, DecisionResult, Purpose, Usage

    if purpose != Purpose.channel_judge or "continue_queue" not in request.questions["floor"].options:
        raise ValueError("The eval stub only answers the floor question")
    return DecisionResult(
        provider="eval",
        model=STUB,
        requested_model=STUB,
        answers={"floor": DecisionAnswer(choice="continue_queue", probabilities={}, confidence=None)},
        usage=Usage(model=STUB),
        attempts=0,
    )


@contextmanager
def _sol_judge(settings, key):
    """Keep the forced Sol model on every Codex role. Bind only the Judge separately at gateway assembly."""
    from fireside_llm.decision import DecisionRoute
    from fireside_llm.gateway import Gateway
    from fireside_llm.secrets import SecretsStore

    llm = settings["llm"]
    if key:
        judge = DecisionRoute("llm.slots.cheap", LUNA, "Eval uses the metered Luna Judge with an explicit key.")
        llm = {
            **llm,
            "models": {**llm["models"], LUNA: {"provider": "openai", "model": "gpt-6-luna"}},
            "slots": {**llm.get("slots", {}), "cheap": LUNA},
        }
    else:
        judge = DecisionRoute("decision_model", STUB, "Eval has no direct key. The stub always continues the queue.")
    # The gateway alone receives the key in memory. The Codex child inherits no provider credential.
    store = partial(SecretsStore, env={"OPENAI_API_KEY": key} if key else {})
    with (
        patch.dict(settings, llm=llm),
        patch("fireside_bootstrap.container.SecretsStore", store),
        patch("fireside_llm.gateway.select_decision_route", return_value=judge),
        patch.object(Gateway, "decide", Gateway.decide if key else _continue_queue),
    ):
        yield judge.model


@contextmanager
def route(arm, settings, out: Path, secrets: Path | None):
    """Guard resolution, transport and metering independently. Only Luna may use the direct API."""
    if arm not in ("luna", "sol"):
        if settings.get("model") != "test":
            raise ValueError("Select a guarded live arm or the test model")
        yield
        return
    from fireside_llm._pai import Metering, ModelPool, get_current_metering
    from fireside_llm.ledger import UsageLedger
    from fireside_models.llm import Purpose

    expected = SOL if arm == "sol" else LUNA
    if settings.get("model") != expected:
        raise ValueError(f"{arm} must select {expected}")
    key = _openai_key(secrets)
    budget = Budget(out / "luna.jsonl") if arm == "luna" or key else None
    model = ModelPool.model
    send = httpx2.AsyncHTTPTransport.handle_async_request
    after = Metering.after_response
    record = UsageLedger.record

    def resolve(pool, spec):
        if not budget or spec.id != LUNA or spec.api_model != "gpt-6-luna":
            raise ValueError("Direct provider disabled for this model")
        return model(pool, spec)

    async def wire(transport, request):
        if not budget:
            raise ValueError("The subscription arm has no HTTP model route")
        meter = get_current_metering()
        if arm == "sol" and meter.purpose != Purpose.channel_judge:
            raise ValueError("Only the subscription Judge may call Luna")
        budget.request(meter, request.url, json.loads(await request.aread()))
        return await send(transport, request)

    def response(meter, result):
        if budget is None:
            raise ValueError("Unexpected direct response on the subscription arm")
        budget.settle(meter, result.usage)
        return after(meter, result)

    async def usage(ledger, rec):
        if arm == "sol" and rec.purpose != Purpose.channel_judge:
            allowed = (SOL, "codex")
        elif budget:
            allowed = (LUNA, "openai")
        else:
            raise ValueError("The stub Judge has no provider usage")
        if (rec.model, rec.provider) != allowed:
            raise ValueError("Unexpected metered model or provider")
        return await record(ledger, rec)

    with (
        patch.dict(os.environ),
        patch.object(ModelPool, "model", resolve),
        patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", wire),
        patch.object(Metering, "after_response", response),
        patch.object(UsageLedger, "record", usage),
    ):
        for name in list(os.environ):
            if name.startswith(("FIRESIDE_", "TYPESAFE_", "OPENAI_")) and name != "OPENAI_API_KEY":
                os.environ.pop(name)
        if arm == "sol":
            os.environ.pop("OPENAI_API_KEY", None)
            if settings.get("agents", {}).get("loop") != "codex" or settings["llm"].get("reasoning_effort") != "medium":
                raise ValueError("Sol requires CodexLoop and medium reasoning")
            with subscription(out / "cleanup.jsonl"), _sol_judge(settings, key) as judge:
                yield judge
        else:
            if secrets:
                os.environ["OPENAI_API_KEY"] = key or ""
            if not os.getenv("OPENAI_API_KEY"):
                raise ValueError("No OpenAI credential for Luna")
            yield LUNA
