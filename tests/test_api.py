import io

from conftest import make_user


# --- 인증 -------------------------------------------------------------

def test_register_and_login(client):
    res = client.post("/api/auth/register", json={"username": "hwi", "password": "password123"})
    assert res.status_code == 201
    assert "password" not in res.json and "password_hash" not in res.json

    dup = client.post("/api/auth/register", json={"username": "hwi", "password": "password123"})
    assert dup.status_code == 409

    bad = client.post("/api/auth/login", json={"username": "hwi", "password": "wrong-pass"})
    assert bad.status_code == 401


def test_short_password_is_rejected(client):
    res = client.post("/api/auth/register", json={"username": "hwi", "password": "123"})
    assert res.status_code == 422


def test_protected_endpoints_require_token(client):
    for path in ["/api/materials", "/api/questions", "/api/wrong-notes", "/api/auth/me"]:
        res = client.get(path)
        assert res.status_code == 401, path
        assert res.json["message"] == "로그인이 필요합니다."


def test_me(client, auth):
    assert client.get("/api/auth/me", headers=auth).json["username"] == "hwi"


# --- 학습 자료 --------------------------------------------------------

def test_material_ocr_then_complete_flow(client, auth):
    # 원본의 save-note-ocr → save-note-analysis-complete 흐름
    created = client.post("/api/materials", headers=auth, json={
        "file_name": "note.jpg", "analysis_type": "ocr_only", "ocr_text": "세종 훈민정음 창제",
    })
    assert created.status_code == 201
    mid = created.json["id"]

    updated = client.patch(f"/api/materials/{mid}", headers=auth, json={
        "analysis_type": "note_analysis", "summary": "요약", "duration": 3, "voice_style": "female",
    })
    assert updated.status_code == 200
    assert updated.json["summary"] == "요약"
    assert updated.json["ocr_text"] == "세종 훈민정음 창제"

    listed = client.get("/api/materials?type=note_analysis", headers=auth).json
    assert [m["id"] for m in listed] == [mid]
    assert client.get("/api/materials/latest", headers=auth).json["id"] == mid

    assert client.delete(f"/api/materials/{mid}", headers=auth).status_code == 204
    assert client.get(f"/api/materials/{mid}", headers=auth).status_code == 404


def test_invalid_duration_is_rejected(client, auth):
    res = client.post("/api/materials", headers=auth, json={"file_name": "a.jpg", "duration": 7})
    assert res.status_code == 422


def test_cannot_see_other_users_material(client, auth):
    mid = client.post("/api/materials", headers=auth, json={"file_name": "mine.jpg"}).json["id"]
    other = make_user(client, "other")
    assert client.get(f"/api/materials/{mid}", headers=other).status_code == 404
    assert client.delete(f"/api/materials/{mid}", headers=other).status_code == 404
    assert client.get("/api/materials", headers=other).json == []


# --- 문제와 채점 -------------------------------------------------------

def test_questions_hide_answer(client, auth):
    res = client.get("/api/questions?period=조선&limit=10", headers=auth)
    assert res.status_code == 200
    assert len(res.json) == 3
    for q in res.json:
        assert q["period"] == "조선"
        assert "answer" not in q and "explanation" not in q
        assert len(q["choices"]) == 4


def test_server_grades_and_builds_wrong_notes(client, auth):
    q = client.get("/api/questions?period=근대", headers=auth).json[0]

    wrong = client.post(f"/api/questions/{q['id']}/answers", headers=auth, json={"choice": 1})
    assert wrong.status_code == 201
    assert wrong.json["is_correct"] is False
    assert wrong.json["correct_answer"] == 4

    right = client.post(f"/api/questions/{q['id']}/answers", headers=auth, json={"choice": 4})
    assert right.json["is_correct"] is True

    notes = client.get("/api/wrong-notes", headers=auth).json
    assert len(notes) == 1
    assert notes[0]["user_choice"] == 1 and notes[0]["correct_answer"] == 4

    nxt = client.get("/api/wrong-notes/next", headers=auth).json
    assert nxt["answer_id"] == wrong.json["answer_id"]

    # 맞힌 기록은 오답노트에서 지울 수 없다
    assert client.delete(f"/api/wrong-notes/{right.json['answer_id']}", headers=auth).status_code == 404
    assert client.delete(f"/api/wrong-notes/{wrong.json['answer_id']}", headers=auth).status_code == 204
    assert client.get("/api/wrong-notes/next", headers=auth).status_code == 404


def test_wrong_notes_are_private(client, auth):
    q = client.get("/api/questions", headers=auth).json[0]
    aid = client.post(f"/api/questions/{q['id']}/answers", headers=auth, json={"choice": 1}).json["answer_id"]
    other = make_user(client, "other")
    assert client.get("/api/wrong-notes", headers=other).json == []
    assert client.delete(f"/api/wrong-notes/{aid}", headers=other).status_code == 404


def test_create_question_on_own_material_only(client, auth):
    mid = client.post("/api/materials", headers=auth, json={"file_name": "n.jpg"}).json["id"]
    body = {
        "material_id": mid, "question_text": "테스트 문제", "choices": ["가", "나", "다", "라"],
        "answer": 2, "period": "고려",
    }
    created = client.post("/api/questions", headers=auth, json=body)
    assert created.status_code == 201
    qid = created.json["id"]

    assert client.put(f"/api/questions/{qid}/explanation", headers=auth,
                      json={"explanation": "해설"}).status_code == 204

    other = make_user(client, "other")
    assert client.post("/api/questions", headers=other, json=body).status_code == 404
    assert client.get(f"/api/questions/{qid}", headers=other).status_code == 404

    public_id = client.get("/api/questions", headers=auth).json[0]["id"]
    res = client.put(f"/api/questions/{public_id}/explanation", headers=auth, json={"explanation": "x"})
    # 공용 문제이거나(403) 방금 만든 내 문제가 뽑혔을 수 있으므로 내 문제는 제외하고 확인
    if public_id != qid:
        assert res.status_code == 403


def test_deleting_material_removes_its_questions_and_answers(client, auth):
    mid = client.post("/api/materials", headers=auth, json={"file_name": "n.jpg"}).json["id"]
    qid = client.post("/api/questions", headers=auth, json={
        "material_id": mid, "question_text": "삭제될 문제", "choices": ["가", "나", "다", "라"],
        "answer": 1, "period": "고려",
    }).json["id"]
    client.post(f"/api/questions/{qid}/answers", headers=auth, json={"choice": 2})
    assert len(client.get("/api/wrong-notes", headers=auth).json) == 1

    client.delete(f"/api/materials/{mid}", headers=auth)
    assert client.get(f"/api/questions/{qid}", headers=auth).status_code == 404
    assert client.get("/api/wrong-notes", headers=auth).json == []


def test_question_needs_four_choices(client, auth):
    mid = client.post("/api/materials", headers=auth, json={"file_name": "n.jpg"}).json["id"]
    res = client.post("/api/questions", headers=auth, json={
        "material_id": mid, "question_text": "q", "choices": ["a", "b"], "answer": 1, "period": "고려",
    })
    assert res.status_code == 422


# --- 파일 -------------------------------------------------------------

def test_upload_image_local(client, auth):
    data = {"file": (io.BytesIO(b"fake-image"), "필기.jpg")}
    res = client.post("/api/files/images", headers=auth, data=data, content_type="multipart/form-data")
    assert res.status_code == 201
    assert res.json["key"].startswith("images/1/") and res.json["key"].endswith(".jpg")

    served = client.get(res.json["url"].replace("http://localhost", ""))
    assert served.status_code == 200 and served.data == b"fake-image"


def test_upload_rejects_bad_extension(client, auth):
    data = {"file": (io.BytesIO(b"x"), "run.exe")}
    res = client.post("/api/files/images", headers=auth, data=data, content_type="multipart/form-data")
    assert res.status_code == 400


def test_local_storage_refused_on_vercel(client, auth, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    data = {"file": (io.BytesIO(b"x"), "a.wav")}
    res = client.post("/api/files/audio", headers=auth, data=data, content_type="multipart/form-data")
    assert res.status_code == 503


# --- 기타 -------------------------------------------------------------

def test_health_and_docs(client):
    assert client.get("/api/health").json == {"status": "ok"}
    spec = client.get("/openapi.json")
    assert spec.status_code == 200
    assert "/api/wrong-notes" in spec.json["paths"]
    assert not any(p.startswith("/api/files/local") for p in spec.json["paths"])
    assert client.get("/docs").status_code == 200


def test_unexpected_error_hides_details(app, client):
    @app.get("/boom")
    def boom():
        raise RuntimeError("secret db password in message")

    res = client.get("/boom")
    assert res.status_code == 500
    assert "secret" not in res.get_data(as_text=True)
