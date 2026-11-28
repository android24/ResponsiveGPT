"""Non-streaming Anthropic Messages transport for the existing replay services."""

from types import SimpleNamespace

import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError


class AnthropicMessagesClient:
    def __init__(self, *, api_key, base_url, timeout_s=120., client=None):
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=timeout_s, follow_redirects=False)
        self._api_key = api_key

    def create(self, *, model, messages, max_tokens, temperature):
        system, conversation = [], []
        for item in messages:
            if item["role"] == "system":
                if conversation:
                    raise ValueError("Anthropic system instructions must precede conversation messages")
                system.append(item["content"])
            elif item["role"] in {"user", "assistant"}:
                conversation.append(dict(item))
            else:
                raise ValueError("Unsupported Anthropic message role")
        if not conversation or conversation[0]["role"] != "user":
            raise ValueError("Anthropic conversation must start with a user message")
        payload = {"model": model, "max_tokens": max_tokens, "temperature": temperature,
                   "messages": conversation, "thinking": {"type": "disabled"}, "stream": False}
        if system:
            payload["system"] = "\n\n".join(system)
        url = self.base_url + "/v1/messages"
        try:
            response = self.client.post(url, json=payload, headers={
                "x-api-key": self._api_key, "Authorization": "Bearer " + self._api_key,
                "anthropic-version": "2023-06-01", "Content-Type": "application/json"})
        except httpx.TimeoutException as exc:
            raise APITimeoutError(request=exc.request) from exc
        except httpx.RequestError as exc:
            raise APIConnectionError(request=exc.request) from exc
        if not 200 <= response.status_code < 300:
            try:
                body = response.json()
            except ValueError:
                body = {"error": "non-JSON provider error"}
            raise APIStatusError("Anthropic request failed", response=response, body=body)
        try:data = response.json()
        except ValueError:data={'invalid_json_raw':response.text}
        if not isinstance(data,dict):data={'invalid_root_raw':data}
        usage = data.get("usage") or {}
        fields = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        numbers = {key: usage.get(key, 0) for key in fields}
        valid_usage = all(type(v) is int and v >= 0 for v in numbers.values()) and {
            "input_tokens", "output_tokens"
        } <= usage.keys()
        if not valid_usage:
            numbers = dict.fromkeys(fields, 0)
        blocks = data.get("content") or []
        errors = []
        if data.get("model") != model:
            errors.append("provider_model_identity_mismatch")
        if not valid_usage:
            errors.append("provider_usage_missing_or_invalid")
        if not isinstance(blocks, list) or any(not isinstance(b, dict) or b.get("type") != "text" for b in blocks):
            errors.append("nontext_or_thinking_blocks_with_thinking_disabled")
            text = ""
        else:
            text = "".join(b.get("text", "") for b in blocks if isinstance(b.get("text"), str))
        if not text.strip():
            errors.append("empty_provider_text")
        prompt_tokens = numbers["input_tokens"] + numbers["cache_read_input_tokens"] + numbers["cache_creation_input_tokens"]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
            reported_model=data.get("model"), protocol_error=",".join(errors) if errors else None,
            raw_response=data,
            usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=numbers["output_tokens"],
                                  total_tokens=prompt_tokens + numbers["output_tokens"],
                                  prompt_tokens_details=SimpleNamespace(cached_tokens=numbers["cache_read_input_tokens"])) if valid_usage else None,
        )
