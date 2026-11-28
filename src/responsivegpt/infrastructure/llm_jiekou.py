from collections import defaultdict
from contextlib import contextmanager
from copy import deepcopy
import time
import json
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from openai import (
    OpenAI,
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    BadRequestError,
    RateLimitError,
)
from ..domain.logic import coerce_json
from .json_disk_cache import JsonDiskCache
from ..application.call_identity import endpoint_identity, semantic_hash
from .request_ledger import RequestLedger,RequestUnresolved,ReservationExceeded,raw_json
from ..evaluation.request_latency import nearest_rank,pooled_request_latency
from contextvars import ContextVar


RECOVERABLE_ERRORS = (
    APITimeoutError,
    APIConnectionError,
    APIStatusError,
    APIError,
    RateLimitError,
)


def _new_usage_stats():
    return {
        "attempts": 0,
        "successes": 0,
        "failures": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "cached_tokens": 0,
        "cache_hits": 0,
        "cache_misses": 0,
        "latencies_ms": [],
        "models": defaultdict(int),
        "reported_models": defaultdict(int),
        "protocol_failures": 0,
    }


class LLMBudgetExceeded(RuntimeError):
    def __init__(self, context: str, budget_type: str, limit: int):
        super().__init__(
            f"LLM {budget_type} budget exhausted for {context}: {limit}"
        )
        self.context = context
        self.budget_type = budget_type
        self.limit = limit


FATAL_API_ERROR_MARKERS = (
    "not_enough_balance",
    "not enough balance",
    "insufficient_balance",
    "insufficient balance",
    "insufficient_quota",
    "insufficient quota",
    "quota exceeded",
    "billing",
    "payment",
    "invalid api key",
    "incorrect api key",
    "authentication",
    "unauthorized",
    "permission denied",
    "forbidden",
    "model_not_found",
    "model not found",
)


def is_fatal_api_error(exc: Exception) -> bool:
    """Return True for non-transient API failures that should stop a job."""
    text = str(exc).lower()
    name = exc.__class__.__name__.lower()
    status_code = getattr(exc, "status_code", None)
    if any(marker in text for marker in FATAL_API_ERROR_MARKERS):
        return True
    if status_code in {401, 402, 403, 404} and "rate" not in text:
        return True
    return "authentication" in name or "permission" in name


class JiekouChatModel:
    """
    支持：
    1. 主模型
    2. 单次持久发送；不自动重试或 fallback
    3. 不同模型参数兼容
    """

    def __init__(
        self,
        api_key: str,
        base_url: str,
        primary_model: str = "gpt-5.2",
        fallback_model: str | None = None,
        max_completion_tokens: int = 2048,
        timeout_s: float = 120.0,
        max_retries: int = 1,
        seed: int = 0,
        cache_dir: str | None = None,
        cache_enabled: bool = True,
        transport: str = "openai_chat",
        anthropic_base_url: str | None = None,
        cache_scope: dict | None = None,
        request_ledger: RequestLedger | None = None,
    ):
        if transport not in {"openai_chat", "anthropic_messages"}:
            raise ValueError("Unknown chat transport")
        if primary_model.startswith("claude-") and transport != "anthropic_messages":
            raise ValueError("Claude replay requires explicit native Anthropic transport with thinking disabled")
        self._base_url=base_url
        self.transport = transport
        self.anthropic_client = None
        if transport == "anthropic_messages":
            if (not primary_model.startswith("claude-") or fallback_model or max_retries
                    or not anthropic_base_url
                    or urlsplit(anthropic_base_url).hostname != urlsplit(base_url).hostname
                    or urlsplit(anthropic_base_url).scheme != urlsplit(base_url).scheme):
                raise ValueError("Native Claude requires a same-provider explicit endpoint, no retries and no fallback")
            from .anthropic_messages import AnthropicMessagesClient
            self.anthropic_client = AnthropicMessagesClient(api_key=api_key, base_url=anthropic_base_url,
                                                            timeout_s=timeout_s)
        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout_s,
            # Retries are explicit below so every network request is visible
            # to the experiment budget and telemetry.
            max_retries=0,
        )
        self.primary_model = primary_model
        self.fallback_model = fallback_model
        self.max_completion_tokens = max_completion_tokens
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.seed = int(seed or 0)
        self.cache_scope = cache_scope or {}
        self._private_cache_context=ContextVar('private_cache_context',default={})
        self.cache = JsonDiskCache(cache_dir, enabled=cache_enabled)
        self.last_cache_hit = False
        self.last_cache_key = ""
        self._usage_context = "unclassified"
        self._phase_usage_context = "unclassified"
        self._budgets = defaultdict(lambda: {
            "max_attempts": 0,
            "max_tokens": 0,
        })
        self._usage = defaultdict(_new_usage_stats)
        self._phase_usage = defaultdict(_new_usage_stats)
        self.request_ledger=request_ledger
        self.request_scope=None
        self.last_attempt_id=None
        self._operation_id=None
        self._cache_source=None
        self._usage_revision=None

    def bind_ledger(self,ledger):
        if self.request_ledger is not None and self.request_ledger is not ledger and self.request_ledger.rows():
            raise ValueError('Cannot move spent requests to a different run')
        self.request_ledger=ledger
        self._usage_revision=None

    def set_request_scope(self,**scope):
        self.request_scope=scope

    def _ledger(self):
        if self.request_ledger is None:
            run_id=uuid.uuid4().hex
            self.request_ledger=RequestLedger(Path(tempfile.mkdtemp(prefix='responsivegpt-requests-'))/'requests.sqlite',run_id=run_id,identity_hash=semantic_hash(self.call_identity()))
        return self.request_ledger

    def _sync_ledger_usage(self):
        if self.request_ledger is None:return
        revision=self.request_ledger.usage_revision()
        if revision==self._usage_revision:return
        rows=self.request_ledger.usage_rows()
        for field,storage in (('context',self._usage),('phase',self._phase_usage)):
            for key in {r[field] for r in rows}:
                values=self.request_ledger.summary(**{field:key})
                stats=storage[key]
                for name,value in values.items():stats[name]=value
                matching=[r for r in rows if r[field]==key]
                stats['latencies_ms']=[r['latency_ms'] for r in matching if r['latency_status']=='observed']
                stats['latency_observation']=pooled_request_latency([{**r,'run_id':self.request_ledger.run_id} for r in matching])
                stats['models']=defaultdict(int)
                stats['reported_models']=defaultdict(int)
                for row in matching:
                    stats['models'][row['model']]+=1
                    reported=row.get('reported_model')
                    if reported:stats['reported_models'][reported]+=1
        self._usage_revision=revision

    def record_validation_failure(self,exc):
        if self.last_attempt_id is not None and self.request_ledger is not None:
            row=next((r for r in self.request_ledger.rows() if r['attempt_id']==self.last_attempt_id),None)
            if row is not None and row['response'] is not None:
                self.request_ledger.mark(self.last_attempt_id,'invalid_response',{'error_class':type(exc).__name__})
            self._sync_ledger_usage()
        elif hasattr(exc,'raw'):
            self._ledger().cache_use(self._usage_context,self._phase_usage_context,'invalid_response',
                {'raw_response_text':raw_json(exc.raw),'raw_sha256':exc.raw_sha256,'state':'invalid_response'})

    def record_cache_use(self,key,source=None):
        self._ledger().cache_use(self._usage_context,self._phase_usage_context,key,source or self.cache.last_metadata.get('request_source') or {'semantic_cache_key':key,'provenance':'external_or_legacy_cache'})

    def configure_budget(
        self,
        context: str,
        *,
        max_attempts: int = 0,
        max_tokens: int = 0,
    ) -> None:
        if max_attempts < 0 or max_tokens < 0:
            raise ValueError("LLM budgets must be >= 0")
        self._budgets[str(context)] = {
            "max_attempts": int(max_attempts),
            "max_tokens": int(max_tokens),
        }

    def budget_status(self, context: str) -> dict:
        self._sync_ledger_usage()
        context = str(context)
        stats = self._usage[context]
        budget = self._budgets[context]
        max_attempts = int(budget["max_attempts"])
        max_tokens = int(budget["max_tokens"])
        attempts_exhausted = (
            max_attempts > 0 and stats["attempts"] >= max_attempts
        )
        tokens_exhausted = (
            max_tokens > 0 and stats["total_tokens"] + stats.get('reserved_tokens',0) >= max_tokens
        )
        return {
            **budget,
            "attempts": int(stats["attempts"]),
            "total_tokens": int(stats["total_tokens"]),
            "known_tokens": int(stats["total_tokens"]),
            "reserved_tokens": int(stats.get('reserved_tokens',0)),
            "unknown_requests": int(stats.get('unknown_requests',0)),
            "attempts_exhausted": attempts_exhausted,
            "tokens_exhausted": tokens_exhausted,
            "exhausted": attempts_exhausted or tokens_exhausted,
            # Token usage is known only after a response; at most the final
            # admitted request can overshoot this cap.
            "token_overshoot": max(
                0, int(stats["total_tokens"]) - max_tokens
            ) if max_tokens > 0 else 0,
        }

    def budget_exhausted(self, context: str) -> bool:
        return bool(self.budget_status(context)["exhausted"])

    @contextmanager
    def usage_context(self, name: str):
        previous = self._usage_context
        self._usage_context = str(name or "unclassified")
        try:
            yield
        finally:
            self._usage_context = previous

    @contextmanager
    def phase_usage_context(self, name: str):
        previous = self._phase_usage_context
        self._phase_usage_context = str(name or "unclassified")
        try:
            yield
        finally:
            self._phase_usage_context = previous

    @staticmethod
    def _percentile(values: list[float], q: float) -> float:
        return nearest_rank(values,q)

    def usage_summary(self) -> dict:
        self._sync_ledger_usage()
        out = {}
        for context, stats in self._usage.items():
            latencies = list(stats["latencies_ms"])
            out[context] = {
                "attempts": stats["attempts"],
                "successes": stats["successes"],
                "failures": stats["failures"],
                "prompt_tokens": stats["prompt_tokens"],
                "completion_tokens": stats["completion_tokens"],
                "total_tokens": stats["total_tokens"],
                "cached_tokens": stats["cached_tokens"],
                "cache_hits": stats["cache_hits"],
                "cache_misses": stats["cache_misses"],
                "latency_ms_mean": (
                    sum(latencies) / len(latencies) if latencies else 0.0
                ),
                "latency_ms_p50": self._percentile(latencies, 0.50),
                "latency_ms_p95": self._percentile(latencies, 0.95),
                "latency_observation":stats.get('latency_observation'),
                "models": dict(stats["models"]),
                "reported_models": dict(stats["reported_models"]),
                "protocol_failures": stats["protocol_failures"],
                "transport": self.transport,
                "budget": self.budget_status(context),
                "known_tokens": stats["total_tokens"],
                "reserved_tokens": stats.get('reserved_tokens',0),
                "unknown_requests": stats.get('unknown_requests',0),
            }
        return out

    def phase_usage_summary(self) -> dict:
        self._sync_ledger_usage()
        out = {}
        for context, stats in self._phase_usage.items():
            latencies = list(stats["latencies_ms"])
            out[context] = {
                "latency_observation":stats.get('latency_observation'),
                "attempts": stats["attempts"],
                "successes": stats["successes"],
                "failures": stats["failures"],
                "prompt_tokens": stats["prompt_tokens"],
                "completion_tokens": stats["completion_tokens"],
                "total_tokens": stats["total_tokens"],
                "cached_tokens": stats["cached_tokens"],
                "cache_hits": stats["cache_hits"],
                "cache_misses": stats["cache_misses"],
                "latency_ms_mean": (
                    sum(latencies) / len(latencies)
                    if latencies else 0.0
                ),
                "latency_ms_p50": self._percentile(
                    latencies, 0.50
                ),
                "latency_ms_p95": self._percentile(
                    latencies, 0.95
                ),
                "models": dict(stats["models"]),
                "reported_models": dict(stats["reported_models"]),
                "protocol_failures": stats["protocol_failures"],
                "transport": self.transport,
                "known_tokens": stats["total_tokens"],
                "reserved_tokens": stats.get('reserved_tokens',0),
                "unknown_requests": stats.get('unknown_requests',0),
            }
        return out

    def export_usage_state(self) -> dict:
        self._sync_ledger_usage()
        def plain(mapping):
            return {
                key: {
                    **deepcopy(value),
                    "models": dict(value["models"]),
                    "reported_models": dict(value["reported_models"]),
                }
                for key, value in mapping.items()
            }
        return {
            "usage": plain(self._usage),
            "phase_usage": plain(self._phase_usage),
        }

    def import_usage_state(self, state: dict) -> None:
        def restore(target, rows):
            target.clear()
            for key, value in (rows or {}).items():
                stats = _new_usage_stats()
                for field in (
                    "attempts", "successes", "failures",
                    "prompt_tokens", "completion_tokens",
                    "total_tokens", "cached_tokens",
                    "cache_hits", "cache_misses",
                    "protocol_failures",
                ):
                    stats[field] = int(value.get(field, 0) or 0)
                stats["latencies_ms"] = [
                    float(item)
                    for item in value.get("latencies_ms", [])
                ]
                stats["models"].update(value.get("models", {}))
                stats["reported_models"].update(value.get("reported_models", {}))
                target[str(key)] = stats
        restore(self._usage, state.get("usage", {}))
        restore(self._phase_usage, state.get("phase_usage", {}))
        # Episode/checkpoint rollback cannot overwrite the durable cost ledger.
        self._usage_revision=None
        self._sync_ledger_usage()

    def complete_json(self, system: str, user: str) -> dict:
        self.last_attempt_id=None
        self._cache_source=None
        self._operation_id=uuid.uuid4().hex
        self.last_cache_hit = False
        self.last_cache_key = self._cache_key(system, user)
        context_stats = self._usage[self._usage_context]
        phase_stats = self._phase_usage[self._phase_usage_context]

        cached = self.cache.get(self.last_cache_key)
        if isinstance(cached, dict):
            context_stats["cache_hits"] += 1
            phase_stats["cache_hits"] += 1
            self.last_cache_hit = True
            self._cache_source=self.cache.last_metadata.get('request_source')
            self.record_cache_use(self.last_cache_key)
            return deepcopy(cached)

        context_stats["cache_misses"] += 1
        phase_stats["cache_misses"] += 1
        text = self._complete_with_fallback(system, user)

        try:
            obj = coerce_json(text)
            from ..domain.decision_result import require_finite_json
            require_finite_json(obj)
            if self.last_attempt_id:self._ledger().mark(self.last_attempt_id,'parsed',{'parser':'json_object_v2'})
            self.cache.set(
                self.last_cache_key,
                obj,
                metadata=self._cache_metadata(system, user, repaired=False),
            )
            return obj
        except Exception as exc:
            self.record_validation_failure(exc)
            raise

    def complete_messages(self, messages: list[dict], *, temperature: float = 0.0,
                          max_completion_tokens: int = 2000) -> str:
        """Text completion preserving few-shot roles, budgets and usage accounting."""
        if not messages or any(
            item.get("role") not in {"system", "user", "assistant"}
            or not isinstance(item.get("content"), str)
            or not item["content"].strip() for item in messages
        ):
            raise ValueError("Invalid chat messages")
        if max_completion_tokens <= 0:
            raise ValueError("Completion token limit must be positive")
        self.last_attempt_id=None
        self._cache_source=None
        self._operation_id=uuid.uuid4().hex
        payload = {
            "cache_version": "llm_messages_v3_durable_response", "messages": messages,
            "call_identity": self.call_identity(temperature=temperature, max_completion_tokens=max_completion_tokens),
            "primary_model": self.primary_model, "fallback_model": self.fallback_model,
            "temperature": temperature, "max_completion_tokens": max_completion_tokens,
            "seed": self.seed,
            "transport": self.transport,
        }
        self.last_cache_hit = False
        self.last_cache_key = JsonDiskCache.stable_hash(payload)
        stats = self._usage[self._usage_context]
        phase = self._phase_usage[self._phase_usage_context]
        cached = self.cache.get(self.last_cache_key)
        if isinstance(cached, dict) and isinstance(cached.get("text"), str):
            stats["cache_hits"] += 1
            phase["cache_hits"] += 1
            self.last_cache_hit = True
            self._cache_source=self.cache.last_metadata.get('request_source')
            self.record_cache_use(self.last_cache_key)
            return cached["text"]
        stats["cache_misses"] += 1
        phase["cache_misses"] += 1
        response = self._complete_with_fallback(
            "", "", messages=messages, temperature=temperature,
            max_completion_tokens=max_completion_tokens,
        )
        if not isinstance(response, str) or not response.strip():
            raise ValueError("Empty text completion")
        if self.last_attempt_id:self._ledger().mark(self.last_attempt_id,"parsed",{"parser":"text_v2"})
        self.cache.set(self.last_cache_key, {"text": response}, metadata={"request_source":self._cache_source})
        return response

    def _cache_key(self, system: str, user: str) -> str:
        return JsonDiskCache.stable_hash({
            "cache_version": "llm_json_v4_private_scope",
            "call_identity": self.call_identity(),
            "primary_model": self.primary_model,
            "fallback_model": self.fallback_model,
            "max_completion_tokens": self.max_completion_tokens,
            "seed": self.seed,
            "transport": self.transport,
            "system": system,
            "user": user,
        })

    def call_identity(self, *, temperature=None, max_completion_tokens=None):
        endpoint = (self.anthropic_client.base_url if self.transport == "anthropic_messages" else getattr(self.client,"base_url",self._base_url))
        models = [self.primary_model] + ([self.fallback_model] if self.fallback_model else [])
        settings = {model: {
            "temperature": (0.4 if temperature is None else temperature) if not model.startswith("gpt-5") else None,
            "seed": self.seed if self.seed and not model.startswith("gpt-5") and self.transport == "openai_chat" else None,
        } for model in models}
        return {"version":"call_identity_v2", "request_policy":"single_dispatch_no_implicit_retry_or_fallback_v1", "transport":self.transport, "endpoint":endpoint_identity(endpoint),
                "primary_model":self.primary_model,"fallback_model":self.fallback_model,
                "generation_by_model":settings,"max_completion_tokens":max_completion_tokens or self.max_completion_tokens,
                "scope_hash":semantic_hash({**self.cache_scope,**self._private_cache_context.get()})}

    @contextmanager
    def cache_context(self,scope):
        token=self._private_cache_context.set({**self._private_cache_context.get(),**scope})
        try:yield
        finally:self._private_cache_context.reset(token)

    def _cache_metadata(
        self,
        system: str,
        user: str,
        *,
        repaired: bool,
    ) -> dict:
        return {
            "cache_version": "llm_json_v4_private_scope",
            "request_source":self._cache_source,
            "primary_model": self.primary_model,
            "fallback_model": self.fallback_model,
            "max_completion_tokens": self.max_completion_tokens,
            "seed": self.seed,
            "transport": self.transport,
            "usage_context": self._usage_context,
            "phase_usage_context": self._phase_usage_context,
            "system_chars": len(system or ""),
            "user_chars": len(user or ""),
            "repaired": bool(repaired),
        }

    def _complete_with_fallback(self, system: str, user: str, **options) -> str:
        # A transport failure does not prove the provider did not bill it.
        # Neither retry nor model fallback is automatic for a dispatched call.
        return self._complete(system, user, self.primary_model, **options)

    def _request_kwargs(self, model, messages, limit, temperature):
        """Default wire arguments; explicit cloud adapters may specialize them."""
        kwargs={"model":model,"messages":messages,"max_completion_tokens":limit}
        if not model.startswith("gpt-5"):
            kwargs["temperature"]=0.4 if temperature is None else temperature
            if self.seed:kwargs["seed"]=self.seed
        return kwargs

    def _send_request(self, kwargs):
        if self.transport=='anthropic_messages':
            return self.anthropic_client.create(model=kwargs['model'],messages=kwargs['messages'],
                max_tokens=kwargs['max_completion_tokens'],temperature=kwargs.get('temperature',0.4))
        return self.client.chat.completions.create(**kwargs)

    def _complete(self, system: str, user: str, model: str, *, messages=None,
                  temperature=None, max_completion_tokens=None) -> str:
        messages = messages if messages is not None else [
            {"role":"system","content":system},{"role":"user","content":user}]
        limit=max_completion_tokens or self.max_completion_tokens
        kwargs=self._request_kwargs(model,messages,limit,temperature)
        identity=self.call_identity(temperature=temperature,max_completion_tokens=limit)
        context,phase=self._usage_context,self._phase_usage_context
        scope=self.request_scope if self.request_scope is not None else {"operation":self._operation_id or uuid.uuid4().hex}
        key=semantic_hash({"scope":scope,"context":context,"phase":phase,"identity":identity,"request":kwargs})
        ledger=self._ledger()
        # UTF-8 bytes plus conservative framing allowance is an upper bound,
        # not a reported bill. A provider-specific tighter bound needs a version.
        reservation=sum(len(item['content'].encode('utf-8'))+256 for item in messages)+limit
        budget=self._budgets[context]
        try:
            row=ledger.prepare(logical_key=key,context=context,phase=phase,identity=identity,request=kwargs,
                reservation=reservation,model=model,max_attempts=budget['max_attempts'],max_tokens=budget['max_tokens'],request_scope=scope)
        except ReservationExceeded as exc:
            kind=str(exc)
            limit=(ledger.run_limits['max_attempts' if kind=='run_request' else 'max_tokens'] if kind.startswith('run_')
                else budget['max_attempts'] if kind=='request' else budget['max_tokens'])
            raise LLMBudgetExceeded('run' if kind.startswith('run_') else context,kind,limit) from None
        self.last_attempt_id=row['attempt_id']
        self._cache_source={"run_id":ledger.run_id,"attempt_id":row['attempt_id'],"identity_hash":row['identity']}
        if row['response'] is None:
            ledger.dispatch(row['attempt_id'])
            started=time.perf_counter()
            try:
                resp=self._send_request(kwargs)
            except BaseException as exc:
                ledger.record_unknown(row['attempt_id'],exc,latency_ms=(time.perf_counter()-started)*1000);self._sync_ledger_usage();raise
            # Save the full provider object before inspecting choices, protocol,
            # JSON, schema or any business state.
            raw={"provider_response":json.loads(raw_json(resp)),"reported_model":getattr(resp,'reported_model',getattr(resp,'model',None)),
                 "protocol_error":getattr(resp,'protocol_error',None)}
            if 'choices' not in raw['provider_response']:
                raw['provider_response']['choices']=[{'message':{'content':getattr(getattr(c,'message',None),'content',None)}} for c in getattr(resp,'choices',[])]
            if 'usage' not in raw['provider_response']:
                u=getattr(resp,'usage',None)
                raw['provider_response']['usage']={k:getattr(u,k,None) for k in ('prompt_tokens','completion_tokens','total_tokens')}
            ledger.record_response(row['attempt_id'],raw,usage=getattr(resp,'usage',None),latency_ms=(time.perf_counter()-started)*1000)
            row=ledger.get(key)
        raw=json.loads(row['response'])
        self._sync_ledger_usage()
        if row['response_sha256']!=__import__('hashlib').sha256(row['response'].encode()).hexdigest():raise ValueError('Stored response hash mismatch')
        if raw.get('protocol_error'):
            ledger.mark(row['attempt_id'],'invalid_response',{'protocol_error':raw['protocol_error']})
            self._sync_ledger_usage()
            raise ValueError('Claude response failed protocol checks: '+raw['protocol_error'])
        try:
            text=raw['provider_response']['choices'][0]['message']['content']
            if not isinstance(text,str) or not text.strip():raise ValueError('Empty provider text')
        except (KeyError,IndexError,TypeError,ValueError):
            ledger.mark(row['attempt_id'],'invalid_response',{'reason':'missing provider text'})
            raise ValueError('Invalid provider response; raw evidence preserved') from None
        return text
