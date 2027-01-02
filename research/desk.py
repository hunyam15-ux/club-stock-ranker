"""조사하는 Claude 와 일을 주고받는 작업 폴더.

코드는 Claude 를 부르지 않는다. 할 일을 {이름}.md 로 적어 두면 사용자가 쓰는 Claude 가 읽고 조사해서 답을 {이름}.json 에 적는다.
같은 명령을 다시 돌리면 그 답을 읽고 다음 단계로 간다. 답이 없거나 형식이 틀리면 무엇을 해야 하는지 알려 준다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import prompts

MORE = {"dossier": {"searches": int, "pages": dict}, "review": {"separate": bool}, "grade": {"separate": bool}}   # 답 말고 단계마다 더 적는 것
HELP = {"model": "이 답을 쓰는 모델의 ID (예: claude-opus-5-6)", "searches": "웹 검색을 한 횟수 (따옴표 없는 숫자)",
        "pages": {"열어서 읽은 페이지의 전체 주소": {"title": "페이지 제목", "age": "글 날짜 2026-12-01 꼴, 모르면 null"}},
        "separate": "조사 과정을 보지 않은 다른 Claude 가 이 검토를 썼으면 true, 조사한 Claude 가 직접 썼으면 false"}


class Stop(Exception):
    """이대로는 발표할 수 없다(자료에 없는 종목, 너무 적은 조사 등)."""


class Skip(Exception):
    """조사한 Claude 가 이 종목은 마칠 수 없다고 적었다."""


class Wait(Exception):
    """적거나 고칠 답이 남았다. todo: [(할 일 이름, 고칠 곳들. 아직 답이 없으면 빈 목록)]"""

    def __init__(self, *todo):
        super().__init__(", ".join(name for name, _ in todo))
        self.todo = list(todo)


def shape(f):
    """답 형식(prompts.py)을 보기로: {"title": "글", "refs": ["글"], "stance": "buy | wait | avoid"}"""
    if isinstance(f, dict):
        return {k: shape(v) for k, v in f.items()}
    if isinstance(f, list):
        return [shape(f[0])]
    if isinstance(f, tuple):
        return " | ".join(f) if isinstance(f[0], str) else f"{f[0]}~{f[-1]} (따옴표 없는 숫자)"
    return "글"


def fit(v, f, at: str = "") -> list[str]:
    """답이 형식과 다른 곳들"""
    if isinstance(f, dict):
        if not isinstance(v, dict):
            return [f"{at or '파일'}: {{…}} 묶음이어야 합니다"]
        dot = at + "." if at else ""
        return ([f"{dot}{k}: 빠졌습니다" for k in f if k not in v] + [f"{dot}{k}: 없는 항목입니다" for k in v if k not in f]
                + [x for k in f if k in v for x in fit(v[k], f[k], dot + k)])
    if isinstance(f, list):
        return [x for i, y in enumerate(v) for x in fit(y, f[0], f"{at}[{i}]")] if isinstance(v, list) else [f"{at}: […] 목록이어야 합니다"]
    if isinstance(f, tuple):
        return [] if type(v) is type(f[0]) and v in f else [f"{at}: {shape(f)} 가운데 하나여야 합니다"]
    if f is str:
        return [] if isinstance(v, str) and v.strip() else [f"{at}: 글이 비었거나 글이 아닙니다"]
    return [] if type(v) is f else [f"{at}: {HELP[at] if f is not dict else '{주소: {title, age}} 묶음이어야 합니다'}"]


def fit_pages(pages: dict) -> list[str]:
    bad = []
    for url, v in pages.items():
        if not re.match(r"https?://[^\s/]+\.[^\s/]+", url):
            bad.append(f"pages: 주소가 아닙니다: {url}")
        elif not isinstance(v, dict) or not isinstance(v.get("title"), str) or not v["title"].strip():
            bad.append(f"pages: 제목(title)이 없습니다: {url}")
        elif v.get("age") is not None and not re.fullmatch(r"\d{4}-\d\d-\d\d", str(v["age"])):
            bad.append(f"pages: 날짜(age)는 2026-12-01 꼴이거나 null 이어야 합니다: {url}")
    return bad


class Desk:
    def __init__(self, folder: str | Path):
        self.dir = Path(folder)
        self.used: dict[str, dict] = {}      # 읽어 들인 답 파일들. 모델과 검색 횟수를 회차 기록에 남긴다
        self.said: list[str] = []            # 근거 검사 결과. 조사한 Claude 가 보고 고친다

    def ask(self, stage: str, prompt: str, key: str = "", also=lambda answer: [], after=()) -> tuple[dict, dict]:
        """(답, 읽은 페이지들). also: 형식 말고 더 볼 것(틀린 곳들을 돌려주는 함수), after: 이 답보다 먼저 끝나 있어야 하는 답들"""
        name = f"{stage}-{key}" if key else stage
        file = self.dir / f"{name}.json"
        (self.dir / f"{name}.md").write_text(self._task(stage, name, prompt, file), encoding="utf-8", newline="\n")
        if not file.exists():
            raise Wait((name, []))
        try:
            d = json.loads(file.read_text(encoding="utf-8-sig"))   # PowerShell 로 적은 파일은 앞에 BOM 이 붙는다
        except ValueError as e:
            raise Wait((name, [f"JSON 으로 읽을 수 없습니다: {e}"])) from e
        if stage == "dossier" and isinstance(d, dict) and isinstance(d.get("skip"), str) and d["skip"].strip():
            raise Skip(d["skip"])
        bad = fit(d, {"model": str, **MORE.get(stage, {}), "answer": prompts.STAGES[stage][1]})
        if not bad and not re.fullmatch(r"claude-[a-z0-9-]+", d["model"]):
            bad.append(f"model: {HELP['model']}")
        bad = bad or fit_pages(d.get("pages") or {}) + also(d["answer"])
        late = [n for n in after if (self.dir / f"{n}.json").stat().st_mtime > file.stat().st_mtime]
        if late and not bad:
            bad = [f"이 답을 쓴 뒤에 바뀐 것이 있습니다({', '.join(late)}). {name}.md 를 다시 읽고, 고칠 것을 고쳐 다시 저장하세요"]
        if bad:
            raise Wait((name, bad))
        self.used[name] = d
        return d["answer"], d.get("pages") or {}

    @staticmethod
    def _task(stage: str, name: str, prompt: str, file: Path) -> str:
        role, form = prompts.STAGES[stage]
        look = {"model": HELP["model"], **{k: HELP[k] for k in MORE.get(stage, {})}, "answer": shape(form)}
        tail = ("\n- refs 에 쓴 주소는 pages 에 빠짐없이 적습니다. 주소는 열었던 그대로 옮깁니다."
                '\n- 조사를 마칠 수 없으면 {"skip": "이유 한 문장"} 만 적습니다.' if stage == "dossier" else "")
        return (f"# 할 일: {name}\n\n{role}\n\n---\n\n{prompt}\n\n---\n\n## 답을 적는 곳\n\n`{file}`\n\n"
                f"아래 모양의 JSON 을 UTF-8 로 저장합니다. 항목을 빼거나 더하지 않습니다.{tail}\n\n"
                f"```json\n{json.dumps(look, ensure_ascii=False, indent=1)}\n```\n")
