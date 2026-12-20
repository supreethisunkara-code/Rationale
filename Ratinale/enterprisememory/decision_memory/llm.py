"""LLM adapter: Claude API (stdlib only) or an offline heuristic mock for demos and tests."""
import json
import os
import re
import urllib.request

from . import prompts

API_URL = "https://api.anthropic.com/v1/messages"
SYSTEM = {"extract": prompts.EXTRACT, "conflict": prompts.CONFLICT, "answer": prompts.ANSWER}


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in model output")
    return json.loads(text[start:end + 1])


class ClaudeLLM:
    name = "claude"

    def __init__(self, api_key=None, model=None):
        self.api_key = api_key or os.environ["ANTHROPIC_API_KEY"]
        self.model = model or os.environ.get("DM_MODEL", "claude-sonnet-5-5")

    def complete_json(self, task: str, payload: dict) -> dict:
        body = {
            "model": self.model,
            "max_tokens": 3000,
            "system": SYSTEM[task],
            "messages": [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        }
        last = None
        for _ in range(2):
            req = urllib.request.Request(
                API_URL, data=json.dumps(body).encode(),
                headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                         "content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as r:
                data = json.load(r)
            text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
            try:
                return parse_json(text)
            except ValueError as e:  # retry once on malformed output
                last = e
        raise last


def get_llm(force_mock: bool = False):
    if not force_mock and os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("DM_LLM") != "mock":
        return ClaudeLLM()
    from .mock_llm import MockLLM
    return MockLLM()