# 한국史記꾼 API

한국사 학습 서비스 **한국史記꾼**의 백엔드를 Flask로 다시 만든 프로젝트입니다.
학습 기록·오답노트 API에, 한국어 문단 검색과 Claude 기반 문제 생성(RAG)을 더했습니다.

**🔗 데모 (Swagger UI): https://korean-history-api-flask.vercel.app/docs**

| | |
|---|---|
| **원본** | 2025.04 · Microsoft AI School 팀 프로젝트 · 9인 팀 팀장 · FastAPI + Azure ([원본 저장소, 2025 시점](https://github.com/ms-project2nd/korean_history_api/tree/legacy-2025)) |
| **재구축** | 2026.12 · 개인 · Flask + Postgres(Neon) + Vercel |
| **스택** | Python 3.12 · Flask 3 · SQLAlchemy · JWT · BM25F(직접 구현) · Anthropic Claude · pytest |

<br>

## 한눈에 보기

- 📝 **학습 기록 API** — 회원가입·로그인, 문제 풀이와 **서버 채점**, 오답노트
- 🔎 **한국어 문단 검색** — BM25F 직접 구현, 질문 95개로 평가 (**Hit@1 0.895**)
- 🤖 **근거 기반 문제 생성** — 검색한 문단만 근거로 Claude가 4지선다 문제 생성, 형식·인용·주제 검증
- ✅ **검증** — 테스트 51개(SQLite·Postgres), 배포 후 스모크 테스트

<br>

## 바로 써 보기

```bash
BASE=https://korean-history-api-flask.vercel.app

# 1) 문단 검색 (로그인 불필요)
curl -G "$BASE/api/search" --data-urlencode "q=칠지도를 일본에 보낸 왕은?" --data-urlencode "k=3"

# 2) 가입 → 로그인 (임시 아이디)
ME="{\"username\":\"demo_$RANDOM\",\"password\":\"password123\"}"
curl -X POST $BASE/api/auth/register -H "Content-Type: application/json" -d "$ME"
TOKEN=$(curl -s -X POST $BASE/api/auth/login -H "Content-Type: application/json" -d "$ME" \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# 3) 주제로 문제 생성 → 저장된 문제 id로 답 제출
curl -X POST $BASE/api/quiz/generate -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"topic":"칠지도"}'
```

> [!TIP]
> 브라우저에서는 [/docs](https://korean-history-api-flask.vercel.app/docs)에서 로그인 API로 받은 토큰을
> 오른쪽 위 **Authorize** 버튼에 넣으면 모든 API를 바로 호출해 볼 수 있습니다.

<br>

## 구조

```mermaid
flowchart LR
    C(["클라이언트 / Swagger UI"]) --> API

    subgraph API["Flask API · Vercel"]
        direction TB
        A["인증 · 학습 자료<br/>문제 · 채점<br/>오답노트 · 파일"]
        S["/api/search<br/>BM25F 색인<br/>(문단 79개)"]
        G["/api/quiz/generate<br/>검색 → Claude<br/>→ 검증 → 저장"]
        G --> S
    end

    A --> DB[("Postgres<br/>Neon")]
    G --> DB
    S --> DB
    G --> LLM(["Anthropic API<br/>claude-haiku-5-5"])
```

<br>

## 1. 근거 기반 문제 생성 (RAG)

```mermaid
flowchart LR
    T(["주제"]) --> R["검색<br/>상위 4개 문단"]
    R -->|문단 없음| E1["404"]
    R --> C{"Claude<br/>주제를 다루나?"}
    C -->|아니오| E2["404"]
    C -->|예| Q["4지선다 생성<br/>(도구 호출)"]
    Q --> V{"검증<br/>형식 · 인용 · 근거"}
    V -->|실패| Q
    V -->|2회 실패| E3["502"]
    V -->|통과| D[("저장 → 풀이 · 채점")]
```

- 결과는 **JSON 스키마가 정해진 도구 호출**로만 받습니다 (자유 텍스트 파싱 없음).
- 인용한 문단이 실제로 준 문단인지, 정답이 근거에 나오는지(`grounding`) 확인합니다.
- 사용자별·전체 **하루 생성 한도**와 토큰 사용량 기록으로 비용을 관리합니다.
- **운영 확인**: 시대별 주제 12개 → 12/12 성공, 12/12 근거 일치, 응답 중앙값 약 5초

> [!IMPORTANT]
> **배포 후 발견한 문제** — "한글을 만든 임금"으로 생성하자 **구석기 문제**가 나왔습니다.
> 검색이 엉뚱한 문단을 주자 Claude가 그 문단에 충실하게 문제를 만든 것입니다.
> 근거 검증만으로는 부족하다고 보고, **주제를 다루는지 먼저 판단하는 단계**를 추가했습니다.

자세히: [docs/generation.md](docs/generation.md)

<br>

## 2. 한국어 문단 검색과 평가

- **말뭉치**: 선사~일제 강점기 문단 79개. 2025년 인덱스와 같은 필드(`id, title, category, tags, content`)
- **검색**: BM25F 직접 구현. 조사 때문에 형태가 바뀌는 한국어("근초고왕은")를 위해 **한글 2글자 조각**으로 나누고, 제목·태그·본문에 가중치
- **평가**: 질문 95개마다 정답 문단을 지정 (`python scripts/evaluate_search.py`)

| 설정 | Hit@1 | MRR | 어휘 불일치 질문* Hit@1 |
|---|:---:|:---:|:---:|
| 단어 단위 / 본문만 | 0.526 | 0.589 | 0.133 |
| 2글자 조각 / 본문만 | 0.863 | 0.882 | 0.333 |
| **2글자 조각 / 제목·태그·본문 (배포)** | **0.895** | **0.910** | 0.400 |
| 벡터 (bge-m3) | 0.863 | 0.905 | **0.533** |
| 하이브리드 (BM25F + bge-m3) | **0.905** | **0.924** | 0.467 |

\* 질문에 쓴 단어가 본문에 거의 없는 질문 15개. 예: "한글을 만든 임금" (본문에는 "훈민정음"만 있음)

**결론**
- 가장 큰 개선은 **토크나이저**에서 나왔습니다 (Hit@1 0.526 → 0.863).
- 벡터 검색은 바꿔 말한 질문에서만 앞섰고, 하이브리드의 이득은 95문항 중 1~2문항 수준이었습니다.
  2.3GB 모델을 서빙하는 비용에 비해 이득이 작아 **운영은 BM25F로 유지**했습니다.

> [!NOTE]
> 평가 질문은 말뭉치를 쓴 쪽이 만들어 실제 질문보다 쉬울 수 있습니다. 절대값보다 설정 간 차이를 봐 주세요.
> 2025년 수치(P@5 0.90→0.95)는 말뭉치와 채점 방식이 달라 직접 비교할 수 없습니다.

자세히: [docs/search_eval.md](docs/search_eval.md) · [docs/vector_eval.md](docs/vector_eval.md)

<br>

## 3. 2025 원본에서 고친 것

| 원본 | 재구축 |
|---|---|
| 인증 없이 `user_id`를 요청으로 받음 | JWT 로그인, 남의 기록은 404 |
| 정답 여부를 클라이언트가 보냄 | **서버가 채점** |
| 오류도 200 + 내부 메시지 노출 | 상태 코드 구분, 내부 메시지 숨김 |
| `tags`를 문자열로 적재 (검색 실패 원인 추정) | 적재 시 배열 검증 |
| 테스트 없음 | 테스트 51개 |

전체 목록과 원본 엔드포인트 대응표: [docs/changes_from_2025.md](docs/changes_from_2025.md)

<br>

<details>
<summary><b>API 목록</b></summary>

`/api/search`, `/api/documents`, `/api/auth/register`, `/api/auth/login`, `/api/health` 외에는 `Authorization: Bearer <토큰>`이 필요합니다.

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/api/auth/register`, `/api/auth/login` | 회원가입, 로그인 |
| GET | `/api/auth/me` | 내 정보 |
| GET · POST | `/api/materials` | 학습 자료 목록 · 저장 |
| GET · PATCH · DELETE | `/api/materials/{id}` | 학습 자료 상세 · 수정 · 삭제 |
| GET | `/api/questions?period=` | 시대별 문제 (정답 제외) |
| POST | `/api/questions/{id}/answers` | 답 제출 → 서버 채점 |
| GET · DELETE | `/api/wrong-notes`, `/api/wrong-notes/{id}` | 오답노트 |
| GET | `/api/search?q=&k=&category=` | 문단 검색 |
| POST | `/api/quiz/generate` | 문제 생성 |
| POST | `/api/files/images`, `/api/files/audio` | 파일 업로드 |

오류 형식: `{"code": 404, "message": "학습 자료를 찾을 수 없습니다."}`
</details>

<details>
<summary><b>로컬 실행과 테스트</b></summary>

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env              # 비워 두면 SQLite로 동작

flask --app app db upgrade        # 테이블 생성
flask --app app seed              # 샘플 문제 12개 + 검색 문단 79개
flask --app app run --debug       # http://127.0.0.1:5000/docs

pytest -q                                          # 테스트 (SQLite)
TEST_DATABASE_URL="postgresql://..." pytest -q     # 같은 테스트를 Postgres로
python scripts/smoke_test.py https://<배포 주소>    # 배포 서버 점검 (19개 항목)
```
</details>

<details>
<summary><b>Vercel 배포</b></summary>

1. 저장소를 Vercel에 Import (진입점 `app.py`, Flask 자동 인식)
2. Storage 탭에서 Neon(Postgres) 연결 → `DATABASE_URL` 자동 설정
3. 환경 변수
   - `AUTO_MIGRATE=1`: 서버가 뜰 때 마이그레이션과 기본 데이터 입력 (advisory lock으로 한 번만 실행)
   - `ANTHROPIC_API_KEY` (Secret): 문제 생성용. 없으면 생성 API만 503
   - 선택: `JWT_SECRET_KEY`(비우면 DB 주소에서 파생), `CORS_ORIGINS`, `STORAGE_BACKEND=s3`와 `S3_*`
4. `main`에 푸시하면 자동 배포, GitHub Actions가 SQLite·Postgres 테스트 실행

일반 서버: `docker build -t khapi . && docker run -p 8000:8000 --env-file .env khapi`
</details>

<br>

## 한계와 다음 단계

> [!WARNING]
> 문제 생성은 Anthropic API를 호출하므로 사용량만큼 비용이 듭니다. 사용자별 하루 20회, 전체 200회로 제한되어 있습니다.

- 필기 인식·요약·음성 변환(원본의 팀 작업)은 이 저장소에 없습니다.
- 원본 화면(React)은 팀 프론트엔드 작업이었고, 새 API와 연결하는 작업이 남아 있습니다.
- 로그아웃 후 토큰 폐기, 로그인 시도 제한은 아직 없습니다.
