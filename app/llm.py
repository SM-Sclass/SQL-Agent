from google import genai
from google.genai import types
from pydantic import BaseModel

from .observability import LLM_CALLS, TOKENS


class GuardrailError(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


class Budget:
    def __init__(self, max_calls: int, max_tokens: int):
        self.max_calls, self.max_tokens = max_calls, max_tokens
        self.calls = self.tokens_in = self.tokens_out = 0
        self.tool_calls = 0

    def check(self):
        if self.calls >= self.max_calls:
            raise GuardrailError("max_llm_calls")
        if self.tokens_in + self.tokens_out >= self.max_tokens:
            raise GuardrailError("max_tokens")

    def add(self, usage, purpose: str):
        self.calls += 1
        LLM_CALLS.labels(purpose).inc()
        if usage:
            i, o = usage.prompt_token_count or 0, usage.candidates_token_count or 0
            self.tokens_in += i
            self.tokens_out += o
            TOKENS.labels("in").inc(i)
            TOKENS.labels("out").inc(o)

    def record_tool_call(self):
        self.tool_calls += 1


class SQLGen(BaseModel):
    can_answer: bool          # false if the question cannot be answered from the given schema
    sql: str | None = None
    reason: str | None = None  # short reason when can_answer is false


class LLM:
    def __init__(self, api_key: str, model: str):
        self.client = genai.Client(api_key=api_key)
        self.model = model

    async def generate_sql(self, system: str, prompt: str, budget: Budget) -> SQLGen:
        budget.check()
        resp = await self.client.aio.models.generate_content(
            model=self.model, contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system, temperature=0,
                response_mime_type="application/json", response_schema=SQLGen),
        )
        budget.add(resp.usage_metadata, "sql")
        if not resp.text:
            return SQLGen(can_answer=False, reason="model returned empty response")
        try:
            return SQLGen.model_validate_json(resp.text)
        except Exception:  # malformed structured output -> treat as unanswerable, fail closed
            return SQLGen(can_answer=False, reason="model returned invalid output")

    async def stream_answer(self, system: str, prompt: str, budget: Budget):
        budget.check()
        last_usage = None
        stream = await self.client.aio.models.generate_content_stream(
            model=self.model, contents=prompt,
            config=types.GenerateContentConfig(system_instruction=system, temperature=0.2))
        async for chunk in stream:
            if chunk.usage_metadata:
                last_usage = chunk.usage_metadata
            if chunk.text:
                yield chunk.text
        budget.add(last_usage, "answer")
