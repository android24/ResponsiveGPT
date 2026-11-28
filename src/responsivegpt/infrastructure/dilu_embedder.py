"""Embedding adapter; provider/model must match the frozen memory artifact."""

import math

from .embed_ollama import OllamaEmbedder, EmbeddingError


ADA002_PREPROCESSING = {
    "reference": "langchain_0.0.335_OpenAIEmbeddings",
    "tokenizer": "cl100k_base",
    "chunk_tokens": 8191,
    "aggregation": "token_weighted_mean",
    "normalization": "l2",
}


class OpenAICompatibleMemoryEmbedder:
    def __init__(self, client, model):
        self.client = client
        self.model = model
        self._cache = {}
        self.requests = 0
        self.total_tokens = 0
        self.max_requests = 0
        self.max_input_tokens = 0
        self.input_tokens_submitted = 0

    def reserve_request(self, tokens=0):
        if self.max_requests and self.requests >= self.max_requests:
            raise EmbeddingError("DiLu embedding request budget exhausted")
        if self.max_input_tokens and self.input_tokens_submitted + tokens > self.max_input_tokens:
            raise EmbeddingError("DiLu embedding input-token budget exhausted")
        self.requests += 1
        self.input_tokens_submitted += tokens

    def embed(self, text):
        if text not in self._cache:
            self.reserve_request()
            result = self.client.embeddings.create(model=self.model, input=text)
            self.total_tokens += int(getattr(getattr(result, "usage", None), "total_tokens", 0) or 0)
            self._cache[text] = list(result.data[0].embedding)
        return list(self._cache[text])


class OllamaMemoryEmbedder(OllamaEmbedder):
    def __init__(self, base_url, model, expected_digest=None):
        super().__init__(base_url, model, normalize=False, max_chars=0, max_retries=0)
        self.base_url = base_url.rstrip("/")
        self.expected_digest = expected_digest
        self.model_digest = None
        self.requests = 0
        self.max_requests = 0
        self.total_tokens = None  # The legacy local endpoint does not report token usage.

    def _request_embedding(self, text):
        if self.max_requests and self.requests >= self.max_requests:
            raise EmbeddingError("DiLu local embedding request budget exhausted")
        if self.model_digest is None:
            response = self.session.get(self.base_url + "/api/tags", timeout=(5, self.timeout_s))
            response.raise_for_status()
            name = self.model if ":" in self.model else self.model + ":latest"
            matches = [m for m in response.json()["models"] if m.get("name") == name]
            if len(matches) != 1 or not matches[0].get("digest"):
                raise EmbeddingError("Configured local embedding model is not installed")
            digest = matches[0]["digest"]
            if self.expected_digest and digest != self.expected_digest:
                raise EmbeddingError("Local embedding model digest differs from frozen memory")
            self.model_digest = digest
        self.requests += 1
        return super()._request_embedding(text)


class Ada002MemoryEmbedder(OpenAICompatibleMemoryEmbedder):
    """Port the pinned upstream token/chunk/normalization path to the current SDK."""

    preprocessing = ADA002_PREPROCESSING

    def embed(self, text):
        if text not in self._cache:
            import tiktoken

            if not isinstance(text, str) or not text.strip():
                raise ValueError("Embedding text must be nonempty")
            tokens = tiktoken.get_encoding("cl100k_base").encode(text)
            chunks = [tokens[i:i + 8191] for i in range(0, len(tokens), 8191)]
            vectors = []
            for chunk in chunks:
                self.reserve_request(len(chunk))
                result = self.client.embeddings.create(model=self.model, input=[chunk])
                self.total_tokens += int(getattr(getattr(result, "usage", None), "total_tokens", 0) or 0)
                vector = list(result.data[0].embedding)
                if (len(vector) != 1536 or any(type(v) not in (int, float) or not math.isfinite(v) for v in vector)):
                    raise EmbeddingError("Ada002 requires finite 1536-dimensional embeddings")
                vectors.append(vector)
            total = len(tokens)
            mean = [sum(vector[i] * len(chunk) / total for vector, chunk in zip(vectors, chunks))
                    for i in range(1536)]
            norm = math.sqrt(sum(value * value for value in mean))
            if not math.isfinite(norm) or norm == 0:
                raise EmbeddingError("Invalid Ada002 mean embedding norm")
            self._cache[text] = [value / norm for value in mean]
        return list(self._cache[text])


def make_memory_embedder(spec, *, client, env):
    if spec["provider"] == "openai":
        if spec["model"] == "text-embedding-ada-002":
            if spec.get("preprocessing", ADA002_PREPROCESSING) != ADA002_PREPROCESSING:
                raise ValueError("Ada002 preprocessing differs from the pinned upstream path")
            return Ada002MemoryEmbedder(client, spec["model"])
        return OpenAICompatibleMemoryEmbedder(client, spec["model"])
    # A declared embedding-backbone substitution, never an automatic fallback.
    if spec["provider"] != "ollama":
        raise ValueError("Unsupported DiLu embedding provider")
    return OllamaMemoryEmbedder(
        base_url=env.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        model=spec["model"], expected_digest=spec.get("model_digest"),
    )
