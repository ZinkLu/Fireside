"""Process-local routing guards for the two live eval arms. The CLI runs one arm at a time."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import socket
import subprocess
import tempfile
from contextlib import ExitStack, contextmanager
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
            subprocess.run(["rm", "-rf", "--", home], check=True)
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
        self.prior_outstanding = 0
        if ledger.exists():
            for line in ledger.read_text().splitlines():
                entry = json.loads(line)
                self.balance = entry["balance"]
                self.prior_outstanding += int("reserve" in entry) - int("cost" in entry)
        self.pending = set()

    def _post(self, delta: int, **fields):
        balance = self.balance + delta
        if not 0 <= balance <= self.cap:
            raise ValueError(f"Luna reservation exceeds the ${self.cap / 1e6:.2f} direct budget")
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


class DynamicBudget(Budget):
    """Keep the reservation until the response stream is metered, including during a Director overlap."""

    cap = 350_000

    def __init__(self, ledger: Path):
        super().__init__(ledger)
        self.wire = asyncio.Lock()
        self.prefixes = {}
        self.inline = None

    def _reservation(self, meter, body):
        if self.prior_outstanding:
            raise ValueError("Unsettled wire attempt in the dynamic Luna budget")
        items = body.get("input")
        self.inline = (
            tuple(hashlib.sha256(json.dumps(item, ensure_ascii=False).encode()).digest() for item in items)
            if isinstance(items, list)
            else None
        )
        if self.balance + Budget.reserve <= self.cap:
            return Budget.reserve
        # For fully inline text, conservatively allow 2.5 tokens per serialized UTF-8 byte,
        # including schemas and protocol framing. Always cover the full 128k output.
        wire = json.dumps(body, ensure_ascii=False).encode()
        external = ("previous_response_id", "conversation", "prompt", "file_ids")
        media = (
            b'"input_image"',
            b'"input_audio"',
            b'"input_file"',
            b'"item_reference"',
            b'"web_search"',
            b'"file_search"',
        )
        if (
            any(body.get(k) for k in external)
            or any(tag in wire for tag in media)
            or any(tool.get("type") != "function" for tool in body.get("tools", []))
        ):
            return Budget.reserve
        bound = (5 * len(wire) + 1) // 2
        if self.inline and meter.purpose in self.prefixes:
            # A new turn may replace the previous tail. Charge all prior measured input for
            # the shared prefix, plus the entire new envelope and a 64k token margin.
            prior, used = self.prefixes[meter.purpose]
            length = 0
            for old, new in zip(prior, self.inline, strict=False):
                if old != new:
                    break
                length += 1
            if length:
                tail = json.dumps(dict(body, input=items[length:]), ensure_ascii=False).encode()
                bound = min(bound, used + 65_536 + (5 * len(tail) + 1) // 2)
        for ceiling in (256_000, 384_000, 512_000, 640_000):
            if bound <= ceiling:
                # $0.125/M input, $0.50/M output and a further $0.001 margin.
                return ceiling // 8 + 65_000
        return Budget.reserve

    async def reserve_wire(self, meter, url, body):
        if id(meter) in self.pending:
            raise ValueError("Unsettled wire attempt in the dynamic Luna budget")
        await self.wire.acquire()
        try:
            self.reserve = self._reservation(meter, body)
            self.request(meter, url, body)
        except Exception:
            self.wire.release()
            raise

    def settle(self, meter, usage):
        if self.reserve != Budget.reserve and (
            usage.input_tokens > (self.reserve - 65_000) * 8 or usage.output_tokens > 128_000
        ):
            raise ValueError("Usage outside the reserved inline text limits")
        super().settle(meter, usage)
        if self.inline:
            self.prefixes[meter.purpose] = self.inline, usage.input_tokens
            self.inline = None
        self.wire.release()

    def close(self, meter):
        """An unmetered attempt keeps its charge. Wake waiters so they can refuse the ledger."""
        if id(meter) in self.pending:
            self.pending.remove(id(meter))
            self.prior_outstanding += 1
            self.wire.release()


@contextmanager
def dynamic_login(receipts: Path, *, direct=False):
    """Lease the disposable login exclusively. Only the Luna host needs Python IP sockets."""
    import fcntl

    def local_only(connect):
        def guarded(sock, *args):
            if sock.family != socket.AF_UNIX:
                raise PermissionError("No IP transport in the subscription evaluator")
            return connect(sock, *args)

        return guarded

    with Path("/tmp", f"fireside-eval-{os.getuid()}.lock").open("a") as lock, ExitStack() as stack:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stack.enter_context(subscription(receipts))
        env = {k: os.environ[k] for k in ("PATH", "USER", "LANG", "TMPDIR", "CODEX_HOME") if k in os.environ}
        env["HOME"] = env["CODEX_HOME"]
        stack.enter_context(patch.dict(os.environ, env, clear=True))
        if not direct:
            for name in ("connect", "connect_ex"):
                stack.enter_context(patch.object(socket.socket, name, local_only(getattr(socket.socket, name))))
        yield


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
def route(arm, settings, out: Path, secrets: Path | None, *, dynamic=False):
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
    if dynamic and arm == "sol" and secrets is not None:
        raise ValueError("Dynamic Sol requires the stub Judge")
    key = _openai_key(secrets)
    model = ModelPool.model
    send = httpx2.AsyncHTTPTransport.handle_async_request
    after = Metering.after_response
    finish = Metering.finish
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
        body = json.loads(await request.aread())
        if isinstance(budget, DynamicBudget):
            await budget.reserve_wire(meter, request.url, body)
        else:
            budget.request(meter, request.url, body)
        return await send(transport, request)

    def response(meter, result):
        if budget is None:
            raise ValueError("Unexpected direct response on the subscription arm")
        budget.settle(meter, result.usage)
        return after(meter, result)

    async def close(meter, outcome):
        if isinstance(budget, DynamicBudget):
            budget.close(meter)
        return await finish(meter, outcome)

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
        patch.object(Metering, "finish", close),
        patch.object(UsageLedger, "record", usage),
        ExitStack() as stack,
    ):
        if dynamic:
            stack.enter_context(dynamic_login(out / "cleanup.jsonl", direct=arm == "luna"))
        budget = (DynamicBudget if dynamic else Budget)(out / "luna.jsonl") if arm == "luna" or key else None
        for name in list(os.environ):
            if name.startswith(("FIRESIDE_", "TYPESAFE_", "OPENAI_")) and name != "OPENAI_API_KEY":
                os.environ.pop(name)
        if arm == "sol":
            os.environ.pop("OPENAI_API_KEY", None)
            if settings.get("agents", {}).get("loop") != "codex" or settings["llm"].get("reasoning_effort") != "medium":
                raise ValueError("Sol requires CodexLoop and medium reasoning")
            if not dynamic:
                stack.enter_context(subscription(out / "cleanup.jsonl"))
            with _sol_judge(settings, key) as judge:
                yield judge
        elif dynamic:
            from fireside_llm.secrets import SecretsStore

            if not key:
                raise ValueError("Dynamic Luna requires an explicit secrets file")
            store = partial(SecretsStore, env={"OPENAI_API_KEY": key})
            with patch("fireside_bootstrap.container.SecretsStore", store):
                yield LUNA
        else:
            if secrets:
                os.environ["OPENAI_API_KEY"] = key or ""
            if not os.getenv("OPENAI_API_KEY"):
                raise ValueError("No OpenAI credential for Luna")
            yield LUNA
