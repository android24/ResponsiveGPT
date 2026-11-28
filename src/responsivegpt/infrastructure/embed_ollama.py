import json
import math
import os
import time
from typing import Optional, Iterable

import requests
from ..application.call_identity import endpoint_identity, semantic_hash
from .request_ledger import RequestLedger,RequestUnresolved
from .atomic_io import atomic_json
from pathlib import Path
import tempfile
import uuid


class EmbeddingError(RuntimeError):
    pass


class OllamaEmbedder:
    """
    Ollama 本地 embedding 封装。

    设计目标：
    1. 保持轻量：只依赖 requests + Python 标准库
    2. 支持内存缓存 / 可选磁盘缓存
    3. 支持重试，避免 Ollama 偶发失败导致实验中断
    4. 支持 L2 normalization，方便后续 cosine 相似度检索
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_s: int = 30,
        max_retries: int = 2,
        retry_backoff_s: float = 0.5,
        normalize: bool = True,
        cache_dir: Optional[str] = None,
        max_chars: int = 12000,
        request_ledger: RequestLedger | None = None,
        cache_budget=None,
        durable_reuse=False,
    ):
        self.url = base_url.rstrip("/") + "/api/embeddings"
        self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.retry_backoff_s = retry_backoff_s
        self.normalize = normalize
        self.cache_dir = cache_dir
        self.max_chars = max_chars
        self.request_ledger=request_ledger
        self.cache_budget=cache_budget
        self.request_scope=None
        self.last_attempt_id=None
        self.last_source={}
        self.durable_reuse=durable_reuse

        self.session = requests.Session()
        self._memory_cache: dict[str, list[float]] = {}
        self._vector_sources={}

        if self.cache_dir:
            os.makedirs(self.cache_dir, exist_ok=True)

    def embed(self, text: str) -> list[float]:
        text = self._prepare_text(text)
        cache_key = self._cache_key(text)

        cached = self._get_from_cache(cache_key)
        if cached is not None:
            self.last_source=dict(self._vector_sources.get(cache_key) or {'semantic_cache_key':cache_key,'kind':'external_embedding_vector'})
            if self.request_ledger:self.request_ledger.cache_use('retrieval','retrieval',cache_key,self._vector_sources.get(cache_key) or {'semantic_cache_key':cache_key,'kind':'external_embedding_vector'})
            return list(cached)

        vec = self._request_embedding(text)

        if self.normalize:
            vec = self._l2_normalize(vec)

        if self.last_attempt_id and self.request_ledger:
            self._vector_sources[cache_key]={'run_id':self.request_ledger.run_id,'attempt_id':self.last_attempt_id}
        self.last_source=dict(self._vector_sources.get(cache_key) or {'semantic_cache_key':cache_key,'kind':'external_embedding_vector'})
        self._save_to_cache(cache_key, vec)
        return list(vec)

    def set_request_scope(self,**scope):self.request_scope=scope

    def _ledger(self):
        if self.request_ledger is None:
            self.request_ledger=RequestLedger(Path(tempfile.mkdtemp(prefix='responsivegpt-embedding-'))/'requests.sqlite',run_id=uuid.uuid4().hex,identity_hash=semantic_hash(self.embedding_identity()))
        return self.request_ledger

    def embed_many(self, texts: Iterable[str]) -> list[list[float]]:
        """
        当前 Ollama embeddings 接口通常按单条 prompt 调用。
        这里保留批量接口，方便上层 KB 构建统一调用。
        """
        return [self.embed(t) for t in texts]

    def _prepare_text(self, text: str) -> str:
        if text is None:
            raise ValueError("Embedding text cannot be None.")

        text = str(text).strip()

        if not text:
            raise ValueError("Embedding text cannot be empty.")

        if self.max_chars and len(text) > self.max_chars:
            text = text[: self.max_chars]

        return text

    def _request_embedding(self, text: str) -> list[float]:
        payload = {
            "model": self.model,
            "prompt": text,
        }

        ledger=self._ledger()
        identity=self.embedding_identity()
        if self.durable_reuse:
            # Recover semantic KB/query vectors after in-memory eviction or
            # process restart. Credentials, user labels and evaluator targets
            # are not lookup substitutes for exact text + endpoint/model identity.
            prior=ledger.db.execute("SELECT attempt_id FROM attempts WHERE context='retrieval' AND identity=? "
                "AND json_extract(request,'$.model')=? AND json_extract(request,'$.prompt')=? "
                "AND response IS NOT NULL AND state!='invalid_response' ORDER BY rowid DESC LIMIT 1",
                (semantic_hash(identity),self.model,text)).fetchone()
            if prior:
                try:
                    data=json.loads(ledger.response_object(prior['attempt_id'])['http_text']);vec=data.get('embedding')
                    if not isinstance(vec,list) or not vec or any(type(x) not in (int,float) or not math.isfinite(x) for x in vec):raise ValueError('Invalid saved vector')
                    self.last_attempt_id=prior['attempt_id'];ledger.mark(self.last_attempt_id,'parsed',{'durable_semantic_vector_replay':True})
                    ledger.cache_use('retrieval','retrieval',self._cache_key(text),{'run_id':ledger.run_id,'attempt_id':self.last_attempt_id,'kind':'durable_semantic_vector_replay'})
                    return [float(x) for x in vec]
                except (KeyError,ValueError,TypeError,AttributeError):
                    ledger.mark(prior['attempt_id'],'invalid_response',{'reason':'durable_vector_failed_validation'})
        scope=self.request_scope or {'operation':uuid.uuid4().hex}
        key=semantic_hash({'scope':scope,'identity':identity,'payload':payload})
        row=ledger.prepare(logical_key=key,context='retrieval',phase=str(scope.get('experiment_phase','retrieval')),
            identity=identity,request=payload,reservation=len(text.encode('utf-8'))+256,model=self.model,request_scope=scope)
        self.last_attempt_id=row['attempt_id']
        if row['response'] is None:
            ledger.dispatch(row['attempt_id'])
            started=time.perf_counter()
            try:
                resp=self.session.post(
                    self.url,
                    json=payload,
                    timeout=(5, self.timeout_s),
                )
                resp.raise_for_status()
            except BaseException as exc:
                ledger.record_unknown(row['attempt_id'],exc,latency_ms=(time.perf_counter()-started)*1000)
                raise EmbeddingError('Embedding request outcome unknown; no automatic retry') from exc
            raw=resp.text
            # Raw HTTP body lands before JSON/vector validation.
            try:
                data=json.loads(raw)
                count=data.get('prompt_eval_count') if isinstance(data,dict) else None
            except ValueError:data=None;count=None
            usage={'prompt_tokens':count,'completion_tokens':0,'total_tokens':count} if type(count) is int and count>=0 else None
            ledger.record_response(row['attempt_id'],{'http_text':raw},usage=usage,latency_ms=(time.perf_counter()-started)*1000)
            row=ledger.get(key)
        try:
            data=json.loads(json.loads(row['response'])['http_text']);vec=data.get('embedding')
            if not isinstance(vec,list) or not vec or any(type(x) not in (int,float) or not math.isfinite(x) for x in vec):raise ValueError('Invalid embedding vector')
            vec=[float(x) for x in vec]
        except (ValueError,TypeError,KeyError,AttributeError) as exc:
            ledger.mark(row['attempt_id'],'invalid_response',{'error_class':type(exc).__name__})
            raise EmbeddingError('Invalid embedding response; raw body preserved') from exc
        ledger.mark(row['attempt_id'],'parsed',{'parser':'embedding_v2'})
        return vec

    def _cache_key(self, text: str) -> str:
        return semantic_hash({"cache_version":"embedding_v3_request_origin", "identity":self.embedding_identity(),"text":text})

    def embedding_identity(self) -> dict:
        return {"version":"ollama_embedding_v1","endpoint":endpoint_identity(self.url),"model":self.model,
                "normalize":self.normalize,"max_chars":self.max_chars}

    def _get_from_cache(self, key: str) -> Optional[list[float]]:
        if key in self._memory_cache:
            self._touch_memory(key)
            return self._memory_cache[key]

        if not self.cache_dir:
            return None

        path = os.path.join(self.cache_dir, f"{key}.json")
        if not os.path.exists(path):
            return None

        try:
            with open(path, "r", encoding="utf-8") as f:
                vec = json.load(f)
            if isinstance(vec,dict):
                self._vector_sources[key]=vec.get('source') or {}
                vec=vec.get('vector')

            if isinstance(vec, list) and vec:
                vec = [float(x) for x in vec]
                if any(not math.isfinite(x) for x in vec):return None
                self._memory_cache[key] = vec
                self._touch_memory(key)
                return vec

        except Exception:
            return None

        return None

    def _save_to_cache(self, key: str, vec: list[float]) -> None:
        self._memory_cache[key] = list(vec)
        self._touch_memory(key)

        if not self.cache_dir:
            return

        path = os.path.join(self.cache_dir, f"{key}.json")
        tmp_path = path + ".tmp"

        try:
            atomic_json(path,{'vector':vec,'source':self._vector_sources.get(key)})
        except Exception:
            # 缓存失败不应影响主流程
            pass

    def _touch_memory(self,key):
        if self.cache_budget:
            def drop():
                self._memory_cache.pop(key,None);self._vector_sources.pop(key,None)
                if self.cache_dir:
                    path=Path(self.cache_dir)/f'{key}.json'
                    if not path.resolve().is_relative_to(self.cache_budget.root):raise ValueError('Embedding cache is not run-owned')
                    path.unlink(missing_ok=True)
            self.cache_budget.touch(('embedding',id(self),key),drop)

    def _l2_normalize(self, vec: list[float]) -> list[float]:
        norm = math.sqrt(sum(x * x for x in vec))
        if norm <= 1e-12:
            return vec
        return [x / norm for x in vec]
