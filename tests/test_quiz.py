from types import SimpleNamespace

import pytest

from khapi import generation


class FakeClient:
    """Claude 대신 정해 둔 도구 입력을 돌려주는 가짜 클라이언트."""

    def __init__(self, *payloads, fail=False):
        self.payloads = list(payloads)
        self.calls = []
        self.fail = fail
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("API down")
        payload = self.payloads.pop(0) if len(self.payloads) > 1 else self.payloads[0]
        content = [] if payload is None else [SimpleNamespace(type="tool_use", name="submit_question", input=payload)]
        return SimpleNamespace(content=content, usage=SimpleNamespace(input_tokens=500, output_tokens=120))


GOOD = {
    "topic_covered": True,
    "question_text": "4세기에 왜에 칠지도를 보낸 백제의 왕은?",
    "choices": ["고이왕", "근초고왕", "무령왕", "성왕"],
    "answer": 2,
    "explanation": "근초고왕은 왜에 칠지도를 보내는 등 활발한 대외 활동을 펼쳤다.",
    "source_ids": ["baekje-002"],
}


@pytest.fixture
def fake(monkeypatch):
    def install(*payloads, fail=False):
        client = FakeClient(*payloads, fail=fail)
        monkeypatch.setattr(generation, "make_client", lambda: client)
        return client
    return install


def test_generate_saves_question_and_it_can_be_answered(client, auth, fake):
    claude = fake(GOOD)
    res = client.post("/api/quiz/generate", headers=auth, json={"topic": "칠지도"})
    assert res.status_code == 201, res.json
    body = res.json
    assert body["sources"][0]["id"] == "baekje-002"
    assert "baekje-002" in body["retrieved"]
    assert body["grounded"] is True and body["grounding"] >= 0.5

    # Claude에게는 검색된 문단만 근거로 들어간다
    sent = claude.calls[0]
    assert sent["tool_choice"] == {"type": "tool", "name": "submit_question"}
    assert 'id="baekje-002"' in sent["messages"][0]["content"]

    # 저장된 문제는 내 문제로 보이고, 서버가 채점한다
    qid = body["question_id"]
    assert client.get(f"/api/questions/{qid}", headers=auth).json["period"] == "삼국"
    graded = client.post(f"/api/questions/{qid}/answers", headers=auth, json={"choice": 1}).json
    assert graded["is_correct"] is False and graded["correct_answer"] == 2

    from conftest import make_user
    other = make_user(client, "other")
    assert client.get(f"/api/questions/{qid}", headers=other).status_code == 404


def test_generate_without_saving(client, auth, fake):
    fake(GOOD)
    res = client.post("/api/quiz/generate", headers=auth, json={"topic": "칠지도", "save": False})
    assert res.status_code == 201 and res.json["question_id"] is None


def test_retry_when_first_answer_is_invalid(client, auth, fake):
    bad = dict(GOOD, source_ids=["goryeo-001"])  # 주지 않은 문단 인용
    claude = fake(bad, GOOD)
    res = client.post("/api/quiz/generate", headers=auth, json={"topic": "칠지도"})
    assert res.status_code == 201 and len(claude.calls) == 2


@pytest.mark.parametrize("payload", [
    dict(GOOD, choices=["가", "나", "다"]),
    dict(GOOD, choices=["가", "가", "다", "라"]),
    dict(GOOD, answer=5),
    dict(GOOD, source_ids=["not-given"]),
    dict(GOOD, explanation=" "),
    None,  # 도구를 호출하지 않은 응답
])
def test_invalid_output_is_rejected(client, auth, fake, payload, app):
    fake(payload)
    res = client.post("/api/quiz/generate", headers=auth, json={"topic": "칠지도"})
    assert res.status_code == 502
    from khapi.models import GenerationLog
    from khapi.extensions import db
    entry = db.session.scalars(db.select(GenerationLog)).one()
    assert entry.status == "invalid" and entry.input_tokens == 1000  # 두 번 시도한 토큰까지 기록


def test_api_failure_returns_502(client, auth, fake):
    fake(GOOD, fail=True)
    assert client.post("/api/quiz/generate", headers=auth, json={"topic": "칠지도"}).status_code == 502


def test_no_passages_means_no_generation(client, auth, fake):
    claude = fake(GOOD)
    res = client.post("/api/quiz/generate", headers=auth, json={"topic": "zzzz"})
    assert res.status_code == 404 and claude.calls == []


def test_missing_api_key_returns_503(client, auth, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert client.post("/api/quiz/generate", headers=auth, json={"topic": "칠지도"}).status_code == 503


def test_requires_login(client):
    assert client.post("/api/quiz/generate", json={"topic": "칠지도"}).status_code == 401


def test_daily_limit(client, auth, fake, monkeypatch):
    monkeypatch.setenv("GENERATION_USER_DAILY_LIMIT", "2")
    fake(GOOD)
    codes = [client.post("/api/quiz/generate", headers=auth, json={"topic": "칠지도", "save": False}).status_code
             for _ in range(3)]
    assert codes == [201, 201, 429]


def test_grounding_score():
    passages = [{"title": "근초고왕의 백제 전성기", "tags": ["근초고왕"], "content": "근초고왕은 칠지도를 보냈다"}]
    assert generation.grounding_score("근초고왕", passages) == 1.0
    assert generation.grounding_score("광개토 대왕", passages) == 0.0


def test_off_topic_passages_are_refused(client, auth, fake, app):
    # 실제 배포에서 본 실패: "한글을 만든 임금" → 검색이 구석기 문단을 줌 → 구석기 문제가 나옴
    claude = fake({"topic_covered": False, "question_text": "", "choices": [], "answer": 1,
                   "explanation": "", "source_ids": []})
    res = client.post("/api/quiz/generate", headers=auth, json={"topic": "구석기 생활"})
    assert res.status_code == 404 and "다루지 않아" in res.json["message"]
    assert len(claude.calls) == 1  # 재시도하지 않는다
    from khapi.extensions import db
    from khapi.models import GenerationLog
    assert db.session.scalars(db.select(GenerationLog)).one().status == "off_topic"


def test_stringified_arrays_are_accepted(client, auth, fake):
    fake(dict(GOOD, choices='["고이왕", "근초고왕", "무령왕", "성왕"]', source_ids="baekje-002"))
    res = client.post("/api/quiz/generate", headers=auth, json={"topic": "칠지도", "save": False})
    assert res.status_code == 201 and res.json["choices"][1] == "근초고왕"


def test_retry_tells_model_what_was_wrong(client, auth, fake):
    claude = fake(dict(GOOD, answer=9), GOOD)
    assert client.post("/api/quiz/generate", headers=auth, json={"topic": "칠지도"}).status_code == 201
    assert "검증에 실패했다" in claude.calls[1]["messages"][0]["content"]
