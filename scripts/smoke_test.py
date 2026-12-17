"""배포된 API가 실제로 동작하는지 처음부터 끝까지 확인한다. (표준 라이브러리만 사용)

사용법:
    python scripts/smoke_test.py https://<배포 주소>

임시 계정(smoke_xxxxxx)을 하나 만들어 문단 검색, 회원가입 → 로그인 → 문제 조회 → 채점 → 오답노트 →
자료 저장·삭제 → 권한 분리까지 확인하고, 만든 기록은 지운다. 계정 자체는 남는다.
"""
import json
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000").rstrip("/")
results = []


def call(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            raw = res.read()
            return res.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as err:
        raw = err.read()
        try:
            return err.code, json.loads(raw)
        except ValueError:
            return err.code, raw.decode(errors="replace")[:200]


def check(name, ok, detail=""):
    ok = bool(ok)
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not ok else ""))
    return ok


def main():
    print(f"대상: {BASE}\n")
    s, b = call("GET", "/api/health")
    if not check("상태 확인 /api/health (DB 연결 포함)", s == 200 and b == {"status": "ok"}, f"{s} {b}"):
        print("\n서버나 DB에 연결되지 않아 중단합니다.")
        return 1

    s, b = call("GET", "/openapi.json")
    check("API 문서 openapi.json", s == 200 and "/api/wrong-notes" in (b or {}).get("paths", {}), str(s))

    s, b = call("GET", "/api/search?" + urllib.parse.urlencode({"q": "칠지도를 일본에 보낸 왕은?"}))
    hits = (b or {}).get("hits") or []
    check("문단 검색: 칠지도 → 근초고왕 문단이 1위", s == 200 and hits and hits[0]["id"] == "baekje-002", f"{s} {b}")
    check("검색 결과의 tags가 배열", bool(hits) and isinstance(hits[0].get("tags"), list), str(hits[:1]))

    s, b = call("GET", "/api/wrong-notes")
    check("토큰 없이 접근하면 401", s == 401, f"{s} {b}")

    user, pw = f"smoke_{secrets.token_hex(3)}", secrets.token_urlsafe(12)
    s, b = call("POST", "/api/auth/register", {"username": user, "password": pw})
    check("회원가입 201", s == 201, f"{s} {b}")
    s, b = call("POST", "/api/auth/login", {"username": user, "password": "wrong-password"})
    check("틀린 비밀번호 401", s == 401, f"{s} {b}")
    s, b = call("POST", "/api/auth/login", {"username": user, "password": pw})
    token = (b or {}).get("access_token") if s == 200 else None
    if not check("로그인 토큰 발급", bool(token), f"{s} {b}"):
        return 1

    s, b = call("GET", "/api/questions?" + urllib.parse.urlencode({"period": "조선", "limit": 1}), token=token)
    ok = s == 200 and isinstance(b, list) and len(b) == 1
    check("시대별 문제 조회 (샘플 데이터)", ok, f"{s} {b}")
    if not ok:
        print("  → 샘플 문제가 없으면 `flask --app app seed`를 운영 DB에 실행하세요.")
        return 1
    q = b[0]
    check("문제 응답에 정답이 없음", "answer" not in q and "explanation" not in q)

    wrong_choice = 1
    s, b = call("POST", f"/api/questions/{q['id']}/answers", {"choice": wrong_choice}, token)
    graded = s == 201 and b.get("correct_answer") in (1, 2, 3, 4)
    check("답 제출 → 서버 채점", graded, f"{s} {b}")
    if graded and b["correct_answer"] == wrong_choice:  # 1번이 정답이면 다른 번호로 한 번 더 틀린다
        wrong_choice = 2
        s, b = call("POST", f"/api/questions/{q['id']}/answers", {"choice": wrong_choice}, token)
    answer_id = (b or {}).get("answer_id")
    check("오답으로 채점됨", (b or {}).get("is_correct") is False, f"{s} {b}")

    s, b = call("GET", "/api/wrong-notes", token=token)
    check("오답노트에 기록됨", s == 200 and any(n["answer_id"] == answer_id for n in b), f"{s} {b}")

    s, b = call("POST", "/api/materials", {"file_name": "smoke.jpg", "analysis_type": "ocr_only",
                                          "ocr_text": "스모크 테스트"}, token)
    material_id = (b or {}).get("id")
    check("학습 자료 저장", s == 201 and material_id, f"{s} {b}")
    s, b = call("PATCH", f"/api/materials/{material_id}", {"analysis_type": "note_analysis",
                                                          "summary": "요약"}, token)
    check("학습 자료 수정 (OCR 뒤 요약 채우기)", s == 200 and b.get("summary") == "요약", f"{s} {b}")

    other_user, other_pw = f"smoke_{secrets.token_hex(3)}", secrets.token_urlsafe(12)
    call("POST", "/api/auth/register", {"username": other_user, "password": other_pw})
    _, ob = call("POST", "/api/auth/login", {"username": other_user, "password": other_pw})
    other = (ob or {}).get("access_token")
    s, _ = call("GET", f"/api/materials/{material_id}", token=other)
    check("다른 사용자는 내 자료를 못 봄 (404)", s == 404, str(s))
    s, b = call("GET", "/api/wrong-notes", token=other)
    check("다른 사용자의 오답노트는 비어 있음", s == 200 and b == [], f"{s} {b}")

    s, _ = call("DELETE", f"/api/wrong-notes/{answer_id}", token=token)
    check("오답 삭제 204", s == 204, str(s))
    s, _ = call("DELETE", f"/api/materials/{material_id}", token=token)
    check("학습 자료 삭제 204", s == 204, str(s))

    passed = sum(results)
    print(f"\n결과: {passed}/{len(results)} 통과")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
