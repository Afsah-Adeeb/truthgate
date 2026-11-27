"""LLM client (Gemini) with a disk cache, client-side rate limit and retries.

The cache key holds everything that can change the output: model, prompt, question,
sampling settings and the sample index. Same key -> same answer, so a re-run is repeatable.
"""
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, asdict

from . import config


@dataclass
class Generation:
    sql: str
    raw: str
    model_version: str
    latency_s: float
    in_tokens: int
    out_tokens: int
    cached: bool
    error: str = ""


class RateLimiter:
    def __init__(self, rpm: float):
        self.interval = 60.0 / rpm
        self.lock = threading.Lock()
        self.next_time = 0.0

    def wait(self):
        with self.lock:
            now = time.time()
            start = max(now, self.next_time)
            self.next_time = start + self.interval
        time.sleep(max(0.0, start - now))


def extract_sql(text: str) -> str:
    text = (text or "").strip()
    try:
        return json.loads(text)["sql"].strip()
    except Exception:
        pass
    m = re.search(r'"sql"\s*:\s*"((?:[^"\\]|\\.)*)"', text, re.S)
    if m:
        return json.loads(f'"{m.group(1)}"').strip()
    m = re.search(r"```(?:sql)?\s*(.*?)```", text, re.S)
    return (m.group(1) if m else text).strip()


class LLM:
    def __init__(self, model: str = config.MODEL, temperature: float | None = None, seed: int | None = None):
        from google import genai
        from google.genai import types
        self.types = types
        self.model = model
        self.temperature = temperature
        self.seed = seed
        self.client = genai.Client(
            api_key=os.environ.get("GEMINI_API_KEY"),
            http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1), timeout=30_000))
        self.limiter = RateLimiter(config.LLM_RPM)
        config.CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def cache_key(self, system: str, question: str, sample_idx: int) -> str:
        blob = json.dumps({"model": self.model, "system": system, "question": question,
                           "temperature": self.temperature, "seed": self.seed, "sample": sample_idx},
                          sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def generate(self, system: str, question: str, sample_idx: int = 0, use_cache: bool = True) -> Generation:
        key = self.cache_key(system, question, sample_idx)
        path = config.CACHE_DIR / f"{key}.json"
        if use_cache and path.exists():
            g = Generation(**json.loads(path.read_text(encoding="utf-8")))
            g.cached = True
            return g
        cfg = self.types.GenerateContentConfig(
            system_instruction=system, response_mime_type="application/json",
            temperature=self.temperature, seed=self.seed)
        last_err = ""
        for attempt in range(6):
            self.limiter.wait()
            t0 = time.time()
            try:
                r = self.client.models.generate_content(model=self.model, contents=question, config=cfg)
                u = r.usage_metadata
                g = Generation(sql=extract_sql(r.text), raw=r.text or "",
                               model_version=getattr(r, "model_version", "") or "",
                               latency_s=round(time.time() - t0, 2),
                               in_tokens=getattr(u, "prompt_token_count", 0) or 0,
                               out_tokens=getattr(u, "candidates_token_count", 0) or 0, cached=False)
                path.write_text(json.dumps(asdict(g)), encoding="utf-8")
                return g
            except Exception as e:  # 429 / 5xx / timeouts: back off and retry
                last_err = f"{type(e).__name__}: {str(e)[:200]}"
                code = getattr(e, "code", None)
                with open(config.CACHE_DIR.parent / "llm_errors.log", "a", encoding="utf-8") as log:
                    log.write(f"{time.strftime('%H:%M:%S')} attempt={attempt} code={code} {last_err[:150]}\n")
                if code in (400, 401, 403, 404):
                    break
                time.sleep(min(20, 2 ** attempt * 2))
        return Generation(sql="", raw="", model_version="", latency_s=0, in_tokens=0, out_tokens=0,
                          cached=False, error=last_err)
