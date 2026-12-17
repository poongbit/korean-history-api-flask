"""검색 문단을 근거로 Claude가 4지선다 문제를 만든다 (RAG의 생성 단계).

흐름: 주제로 문단 검색 → 상위 문단만 근거로 Claude 호출 → 형식·근거 검증 → (선택) 저장

환각을 줄이려고 두 가지를 지킨다.
1. 근거 문단이 하나도 검색되지 않으면 Claude를 부르지 않는다.
2. Claude가 인용한 문단 id가 실제로 준 문단 안에 있는지, 정답 보기가 그 문단에 근거하는지 확인한다.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

from .search import tokenize_bigram

DEFAULT_MODEL = "claude-haiku-5-5"
MAX_PASSAGES = 4

SYSTEM_PROMPT = """너는 한국사 학습 앱의 문제 출제자다.
반드시 아래 규칙을 지킨다.
- 사용자가 준 <passage> 문단에 적힌 사실만으로 문제와 정답, 해설을 만든다. 문단에 없는 사실은 쓰지 않는다.
- 4지선다 문제 하나를 만든다. 정답은 하나뿐이어야 하고, 오답 보기는 같은 시대의 그럴듯한 다른 인물·제도·사건으로 만든다.
- 해설에는 정답이 왜 맞는지 근거 문단의 내용으로 설명한다.
- source_ids에는 정답의 근거가 된 문단의 id를 적는다. 주어진 문단 id만 쓸 수 있다.
- 먼저 주어진 문단이 요청한 주제를 실제로 다루는지 판단해 topic_covered에 적는다. 주제와 관계없는 문단뿐이라면
  topic_covered를 false로 하고, 다른 주제로 바꿔 문제를 만들지 않는다 (이때 나머지 항목은 빈 값이어도 된다).
- 결과는 반드시 submit_question 도구로 제출한다."""

QUESTION_TOOL = {
    "name": "submit_question",
    "description": "근거 문단으로 만든 4지선다 한국사 문제를 제출한다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "topic_covered": {"type": "boolean",
                              "description": "주어진 문단이 요청한 주제를 다루면 true, 관계없는 문단뿐이면 false"},
            "question_text": {"type": "string", "description": "문제 문장"},
            "choices": {"type": "array", "items": {"type": "string"}, "minItems": 4, "maxItems": 4,
                        "description": "보기 4개. 순서대로 1~4번"},
            "answer": {"type": "integer", "minimum": 1, "maximum": 4, "description": "정답 보기 번호"},
            "explanation": {"type": "string", "description": "근거 문단에 기반한 해설"},
            "source_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                           "description": "정답의 근거가 된 문단 id"},
        },
        "required": ["topic_covered", "question_text", "choices", "answer", "explanation", "source_ids"],
    },
}

# 검색 문단의 시대(category) → 문제의 시대(period) 대응
CATEGORY_TO_PERIOD = {
    "선사": "선사", "고조선": "고조선", "여러 나라": "고조선",
    "고구려": "삼국", "백제": "삼국", "신라": "삼국", "가야": "삼국",
    "남북국": "남북국", "고려": "고려", "조선": "조선", "근대": "근대", "일제 강점기": "근대",
}


class TopicNotCovered(Exception):
    """검색된 문단이 요청한 주제를 다루지 않는다고 Claude가 판단했다."""

    def __init__(self, input_tokens: int = 0, output_tokens: int = 0):
        super().__init__("근거 문단이 주제를 다루지 않음")
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class GenerationError(Exception):
    """Claude 응답이 형식이나 근거 검증을 통과하지 못했다."""

    def __init__(self, message: str, input_tokens: int = 0, output_tokens: int = 0):
        super().__init__(message)
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


@dataclass
class GeneratedQuestion:
    question_text: str
    choices: list[str]
    answer: int
    explanation: str
    source_ids: list[str]
    grounding: float  # 정답 보기의 2글자 조각 중 근거 문단에 나오는 비율
    model: str
    input_tokens: int
    output_tokens: int

    @property
    def grounded(self) -> bool:
        return self.grounding >= 0.5


def build_user_prompt(topic: str, passages: list[dict]) -> str:
    blocks = "\n".join(
        f'<passage id="{p["id"]}" title="{p["title"]}" category="{p["category"]}">\n{p["content"]}\n</passage>'
        for p in passages
    )
    return f"주제: {topic}\n\n근거 문단:\n{blocks}\n\n위 문단만 근거로 이 주제에 대한 4지선다 문제를 하나 만들어 제출해."


def grounding_score(answer_text: str, passages: list[dict]) -> float:
    """정답 보기가 근거 문단에 실제로 나오는지 대략 잰다 (2글자 조각 겹침 비율)."""
    grams = {t for t in tokenize_bigram(answer_text) if len(t) == 2} or set(tokenize_bigram(answer_text))
    if not grams:
        return 0.0
    source = set(tokenize_bigram(" ".join(f"{p['title']} {' '.join(p['tags'])} {p['content']}" for p in passages)))
    return round(len(grams & source) / len(grams), 3)


def _as_list(value):
    """모델이 배열을 JSON 문자열로 감싸 보내는 경우를 풀어 준다."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    return parsed
            except ValueError:
                pass
        return [line.strip() for line in text.splitlines() if line.strip()]
    return value


def validate(raw: dict, passages: list[dict]) -> dict:
    """Claude가 낸 도구 입력을 검사하고 정리한다. 문제가 있으면 GenerationError."""
    raw = dict(raw)
    if "choices" not in raw and all(f"choice{i}" in raw for i in range(1, 5)):
        raw["choices"] = [raw[f"choice{i}"] for i in range(1, 5)]
    for key in ("choices", "source_ids"):
        if key in raw:
            raw[key] = _as_list(raw[key])
    try:
        question = str(raw["question_text"]).strip()
        choices = [str(c).strip() for c in raw["choices"]]
        answer = int(raw["answer"])
        explanation = str(raw["explanation"]).strip()
        source_ids = [str(s).strip() for s in raw["source_ids"]]
    except (KeyError, TypeError, ValueError) as err:
        shape = {k: type(v).__name__ for k, v in raw.items()}
        raise GenerationError(f"필수 항목 누락 또는 형식 오류: {err}; 받은 항목 {shape}") from err
    if not question or not explanation:
        raise GenerationError("문제나 해설이 비어 있음")
    if len(choices) != 4 or any(not c for c in choices) or len(set(choices)) != 4:
        raise GenerationError(f"보기는 서로 다른 4개여야 함: {choices}")
    if not 1 <= answer <= 4:
        raise GenerationError(f"정답 번호 범위 오류: {answer}")
    given = {p["id"] for p in passages}
    if not source_ids or not set(source_ids) <= given:
        raise GenerationError(f"주어지지 않은 문단을 인용함: {sorted(set(source_ids) - given)}")
    return {"question_text": question, "choices": choices, "answer": answer,
            "explanation": explanation, "source_ids": list(dict.fromkeys(source_ids))}


def make_client():
    """Anthropic 클라이언트. 키가 없으면 None (테스트에서는 이 함수를 바꿔 끼운다)."""
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return None
    import anthropic

    return anthropic.Anthropic(api_key=key, timeout=30.0, max_retries=1)


def generate_question(client, topic: str, passages: list[dict], model: str | None = None,
                      attempts: int = 2) -> GeneratedQuestion:
    """Claude를 호출해 문제를 만든다. 검증에 실패하면 한 번 더 시도한다."""
    model = model or os.getenv("ANTHROPIC_MODEL", DEFAULT_MODEL)
    used_in = used_out = 0
    last_error = None
    for attempt in range(attempts):
        prompt = build_user_prompt(topic, passages)
        if attempt and last_error is not None:
            # 같은 요청을 반복하지 않고, 무엇이 틀렸는지 알려 주고 다시 시도한다
            prompt += f"\n\n이전 제출이 검증에 실패했다: {last_error}\n모든 항목을 스키마대로 채워 다시 제출해."
        response = client.messages.create(
            model=model,
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=[QUESTION_TOOL],
            tool_choice={"type": "tool", "name": "submit_question"},
            messages=[{"role": "user", "content": prompt}],
        )
        used_in += getattr(response.usage, "input_tokens", 0) or 0
        used_out += getattr(response.usage, "output_tokens", 0) or 0
        block = next((b for b in response.content if getattr(b, "type", None) == "tool_use"), None)
        if block is None:
            last_error = GenerationError("도구 호출이 없는 응답")
            continue
        if block.input.get("topic_covered") is False:
            raise TopicNotCovered(used_in, used_out)
        try:
            q = validate(block.input, passages)
        except GenerationError as err:
            last_error = err
            continue
        cited = [p for p in passages if p["id"] in q["source_ids"]]
        return GeneratedQuestion(
            **q, grounding=grounding_score(q["choices"][q["answer"] - 1], cited),
            model=model, input_tokens=used_in, output_tokens=used_out,
        )
    raise GenerationError(str(last_error), used_in, used_out)
