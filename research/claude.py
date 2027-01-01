"""Claude 호출 한 곳. 웹 검색, 긴 작업 이어받기, 거절·형식 오류 처리, 비용 계산을 여기서만 한다."""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import anthropic

log = logging.getLogger("research")


class Stop(Exception):
    """이 단계의 답을 쓸 수 없다(거절, 형식 오류, 길이 초과)."""


def cost_of(usage, price: dict) -> float:
    """응답 하나의 비용(달러). 거절로 다른 모델이 이어 답한 경우는 반영하지 못하므로 어림값이다."""
    tools = getattr(usage, "server_tool_use", None)
    return ((usage.input_tokens or 0) * price["input"]
            + (usage.cache_creation_input_tokens or 0) * price["cache_write"]
            + (usage.cache_read_input_tokens or 0) * price["cache_read"]
            + (usage.output_tokens or 0) * price["output"]) / 1e6 + (tools.web_search_requests if tools else 0) * price["search"]


def found_pages(content) -> dict[str, dict]:
    """이번 답에서 검색이 실제로 돌려준 페이지: 주소 → 제목·날짜. 검색이 실패하면 content 가 목록이 아니다."""
    out = {}
    for b in content:
        if b.type == "web_search_tool_result" and isinstance(b.content, list):
            for r in b.content:
                out[r.url] = {"title": r.title, "age": r.page_age}
    return out


class Claude:
    via = "Claude API"

    def __init__(self, cfg: dict, client=None):
        self.cfg, self.client = cfg, client or anthropic.Anthropic(max_retries=5)   # 키는 환경변수 ANTHROPIC_API_KEY 에서 읽는다
        self.spent, self.searches, self.models = 0.0, 0, set()

    def _send(self, kw: dict):
        """한 번 보내고 완성된 답을 받는다. SDK 는 답을 받던 중에 끊기면 다시 보내지 않고, 서버가 오래 바쁘면 그만두므로 기다렸다 두 번 더 해 본다."""
        for wait in (30, 120, None):
            try:
                with self.client.beta.messages.stream(**kw) as st:
                    return st.get_final_message()
            except anthropic.APIError as e:
                code = getattr(e, "status_code", 0)
                if wait is None or (400 <= code < 500 and code not in (408, 409, 429)):   # 키·잔액·요청 내용 문제는 기다려도 그대로다
                    raise
                log.warning("응답을 받지 못함(%s) — %d초 뒤 다시", type(e).__name__, wait)
                time.sleep(wait)

    def ask(self, stage: str, system: str, prompt: str, schema: dict, searches: int = 0, key: str = "") -> tuple[dict, dict]:
        """(형식에 맞춘 답, 검색이 돌려준 페이지들)"""
        kw = {
            "model": self.cfg["model"], "max_tokens": 32000, "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "output_config": {"effort": self.cfg["effort"][stage], "format": {"type": "json_schema", "schema": schema}},
            "cache_control": {"type": "ephemeral"},   # 검색을 거듭할 때 앞부분을 싸게 다시 읽는다
            # 안전 분류기가 잘못 막으면 서버가 다른 Claude 로 이어서 답하게 한다
            "betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default",
        }
        if searches:
            kw["tools"] = [{"type": "web_search_20260318", "name": "web_search", "max_uses": searches}]
        first, pages, retried, t0 = kw["messages"], {}, False, time.time()
        for _ in range(12):
            msg = self._send(kw)
            self.spent += cost_of(msg.usage, self.cfg["price_usd"])
            tools = getattr(msg.usage, "server_tool_use", None)
            self.searches += tools.web_search_requests if tools else 0
            self.models.add(msg.model)
            pages |= found_pages(msg.content)
            if msg.stop_reason == "pause_turn":              # 검색이 길어져 서버가 쉬어 감 → 그대로 돌려보내면 이어서 한다
                kw["messages"] = kw["messages"] + [{"role": "assistant", "content": msg.content}]
                if getattr(msg, "container", None):
                    kw["container"] = msg.container.id
                continue
            if msg.stop_reason == "schema_enforcement_failed" and not retried:   # 형식을 못 맞춘 답은 버리고 처음부터 한 번 더
                retried = True
                kw["messages"] = first
                kw.pop("container", None)
                continue
            break
        log.info("%s %s: %s, %.0f초, 누적 $%.2f · 검색 %d회", stage, key, msg.stop_reason, time.time() - t0, self.spent, self.searches)
        if msg.stop_reason != "end_turn":
            raise Stop(f"{stage} {key}: {msg.stop_reason}".strip())
        text = next((b.text for b in reversed(msg.content) if b.type == "text"), "")
        try:
            return json.loads(text), pages
        except ValueError as e:
            raise Stop(f"{stage} {key}: 답이 JSON 이 아님") from e


class Replay:
    """폴더에 적어 둔 답을 차례로 돌려준다: {단계}[-{키}].json = {"answer": …, "pages": {주소: {"title", "age"}}}
    사람이 지켜보는 Claude 세션에서 조사한 결과를 같은 검사·저장 과정에 태우거나, 돈 들이지 않고 시험할 때 쓴다."""

    spent, searches = 0.0, 0

    def __init__(self, folder: str | Path):
        self.dir = Path(folder)
        meta = json.loads((self.dir / "meta.json").read_text(encoding="utf-8"))
        self.via, self.searches, self.models = meta["via"], meta.get("searches", 0), set(meta["models"])

    def ask(self, stage, system, prompt, schema, searches=0, key=""):
        p = self.dir / f"{stage}{'-' + key if key else ''}.json"
        if not p.exists():
            raise Stop(f"{p.name} 없음")
        d = json.loads(p.read_text(encoding="utf-8"))
        return d["answer"], d.get("pages") or {}
