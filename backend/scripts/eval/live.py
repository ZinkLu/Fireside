"""Process-local routing guards for the two live eval arms. The CLI runs one arm at a time."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx2
import yaml

LUNA = "openai:gpt-6-luna"
SOL = "openai:gpt-6.1-sol"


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


@contextmanager
def route(arm, settings, out: Path, secrets: Path | None):
    """Guard resolution, transport and metering independently. No API credential reaches Sol's Judge."""
    if arm not in ("luna", "sol"):
        if settings.get("model") != "test":
            raise ValueError("Select a guarded live arm or the test model")
        yield
        return
    from fireside_llm._pai import Metering, get_current_metering
    from fireside_llm.gateway import Gateway
    from fireside_llm.ledger import UsageLedger

    expected = SOL if arm == "sol" else LUNA
    if settings.get("model") != expected:
        raise ValueError(f"{arm} must select {expected}")
    budget = Budget(out / "luna.jsonl") if arm == "luna" else None
    model = Gateway.model
    send = httpx2.AsyncHTTPTransport.handle_async_request
    after = Metering.after_response
    record = UsageLedger.record

    def resolve(gateway, spec):
        if not budget or spec.id != LUNA or spec.api_model != "gpt-6-luna":
            raise ValueError("Direct provider disabled for this model")
        return model(gateway, spec)

    async def wire(transport, request):
        if not budget:
            raise ValueError("The subscription arm has no HTTP model route")
        budget.request(get_current_metering(), request.url, json.loads(await request.aread()))
        return await send(transport, request)

    def response(meter, result):
        if budget is None:
            raise ValueError("Unexpected direct response on the subscription arm")
        budget.settle(meter, result.usage)
        return after(meter, result)

    async def usage(ledger, rec):
        if rec.model != expected or rec.provider != ("codex" if arm == "sol" else "openai"):
            raise ValueError("Unexpected metered model or provider")
        return await record(ledger, rec)

    with (
        patch.dict(os.environ),
        patch.object(Gateway, "model", resolve),
        patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", wire),
        patch.object(Metering, "after_response", response),
        patch.object(UsageLedger, "record", usage),
    ):
        for key in list(os.environ):
            if key.startswith(("FIRESIDE_", "TYPESAFE_", "OPENAI_")) and key != "OPENAI_API_KEY":
                os.environ.pop(key)
        if arm == "sol":
            os.environ.pop("OPENAI_API_KEY", None)
            if settings.get("agents", {}).get("loop") != "codex" or settings["llm"].get("reasoning_effort") != "medium":
                raise ValueError("Sol requires CodexLoop and medium reasoning")
            with subscription(out / "cleanup.jsonl"):
                yield
        else:
            if secrets:
                os.environ["OPENAI_API_KEY"] = yaml.safe_load(secrets.read_bytes())["providers"]["openai"]
            if not os.getenv("OPENAI_API_KEY"):
                raise ValueError("No OpenAI credential for Luna")
            yield
