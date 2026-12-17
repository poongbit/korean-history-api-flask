# 한국史記꾼 학습 기록 API (Flask 재구축판)

한국사 오디오 학습 서비스 **한국史記꾼**의 학습 기록·오답노트 백엔드와 한국사 문단 검색(RAG의 검색 단계)을 Flask로 다시 만든 저장소입니다.

> **이 저장소의 이력**
> - **2025.04 (원본)**: Microsoft AI School 2차 팀 프로젝트. 9인 팀, 저는 팀장과 데이터 파트를 맡았습니다.
>   원본 API는 제가 FastAPI와 Azure MySQL로 만들었고, GitHub Actions로 Azure Web App에 배포했습니다.
>   원본: [ms-project2nd/korean_history_api](https://github.com/ms-project2nd/korean_history_api)
> - **2026.12 (재구축)**: Azure 환경을 더는 쓸 수 없게 되어, 원본 코드를 다시 읽고 부족했던 점을 고치며
>   Flask + SQLAlchemy로 새로 구현했습니다. 배포 대상은 Vercel입니다.

**데모: https://korean-history-api-flask.vercel.app/docs** (Swagger UI에서 바로 호출해 볼 수 있습니다)

---

## 서비스에서 이 API가 맡는 부분

```
[React 화면] ──▶ [AI 처리: 필기 인식 → 요약 → 음성, 문제 생성]   ← 팀 작업 (Azure OpenAI·Speech), 이 저장소에 없음
      │                    │
      │                    └─ 근거 검색: 2025년 Azure AI Search 인덱스 (필드·전처리 설계는 제 작업)
      │                               → 2026년 이 저장소의 /api/search 로 재구현
      │
      └──────▶ [이 API: 계정, 학습 자료, 문제, 채점, 오답노트, 파일, 문단 검색]   ← 제 작업
                        │
                        ├─ Postgres (SQLAlchemy)
                        └─ S3 호환 저장소 (이미지·음성)
```

필기 인식·요약·음성 변환은 이 저장소에 없습니다. 문제 생성은 검색(BM25F) → 생성(Claude) → 검증 흐름으로 다시 구현했고, 공용 샘플 문제 12개도 넣어 두어 API 키 없이도 풀이·채점·오답노트를 시험할 수 있습니다.

## 근거 기반 문제 생성 (RAG)

`POST /api/quiz/generate {"topic": "칠지도"}` (로그인 필요)

1. **검색**: 주제로 문단을 찾아 상위 4개만 고릅니다. 근거 문단이 없으면 Claude를 호출하지 않고 404를 돌려줍니다.
2. **생성**: 검색된 문단만 근거로 Claude(`claude-haiku-5-5`)가 4지선다 문제를 만듭니다. 결과는 JSON 스키마가 정해진
   도구 호출(`submit_question`)로만 받아 자유 텍스트 파싱을 하지 않습니다.
3. **검증**: 보기가 서로 다른 4개인지, 정답 번호가 1~4인지, **인용한 문단 id가 실제로 준 문단 안에 있는지** 확인하고,
   실패하면 한 번 더 시도한 뒤 502를 돌려줍니다. 정답 보기가 근거 문단에 실제로 나오는 정도(`grounding`)도 함께 계산합니다.
4. **주제 확인**: 실제 배포에서 "한글을 만든 임금"으로 생성했더니, 검색이 구석기 문단을 돌려주고 Claude가 그 문단에
   충실한 **구석기 문제**를 만들었습니다. 근거 검증은 통과했지만 주제와는 맞지 않는 결과였습니다. 그래서 Claude가 먼저
   "문단이 주제를 다루는지"(`topic_covered`)를 판단하게 하고, 아니면 생성하지 않고 404를 돌려주도록 바꿨습니다.
5. **저장**: 만든 문제는 내 문제로 저장되어 `/api/questions/{id}/answers`로 풀고, 틀리면 오답노트에 쌓입니다.
6. **비용 관리**: 사용자별·전체 하루 생성 횟수 제한(기본 20회·200회), 모든 호출의 토큰 사용량과 검증 결과를 `generation_logs`에 기록합니다.

**운영 확인 (2026-12-17, claude-haiku-5-5)**: 시대별 주제 12개로 생성해 12개 모두 성공했고, 12개 모두 정답 보기가 근거 문단에
나왔습니다 (grounding ≥ 0.5). 응답 시간 중앙값은 약 5초입니다. 처음 배포에서는 모델이 보기 목록을 스키마와 다른 모양으로 보내
검증에 계속 실패한 경우가 있어, 문자열로 감싼 배열을 풀고 재시도할 때 실패 이유를 알려 주도록 고쳤습니다.
"한글을 만든 임금"과 "별을 관찰하던 신라의 건축물"처럼 검색이 정답 문단을 상위 4개에 못 올린 주제는 생성하지 않고 404를 돌려줍니다.

테스트는 Claude 대신 가짜 클라이언트로 형식 오류, 잘못된 인용, 재시도, API 장애, 한도 초과를 검증합니다 (`tests/test_quiz.py`).

## 한국사 문단 검색과 평가

`GET /api/search?q=칠지도를 일본에 보낸 왕은?` → 관련 문단을 점수순으로 돌려줍니다 (로그인 불필요).

- **말뭉치**: 선사~일제 강점기 한국사 문단 79개 (`data/corpus.jsonl`). 2025년 인덱스와 같은 필드 구성
  (`id, title, category, tags, content, sourcepage`)을 쓰되, 원본은 강의 자료에서 만든 것이라 공개하지 않고
  교과서 수준 사실로 새로 작성했습니다.
- **검색**: BM25F를 직접 구현했습니다 (`khapi/search.py`). 한국어는 조사가 붙어 "근초고왕은", "근초고왕의"처럼
  형태가 바뀌므로 단어와 함께 한글 2글자 조각으로 나누고, 제목·태그·본문에 가중치를 다르게 줍니다.
- **2025년 실수의 재발 방지**: 당시 `tags`를 배열 필드로 설계해 놓고 `"['고이왕', '율령']"` 같은 문자열로 올렸습니다.
  지금은 적재할 때 형식을 검사해 배열로 바꾸고, 적재 직후 모든 문서의 `tags`가 배열인지 확인합니다.
- **평가**: 질문 95개마다 정답 문단을 지정하고 설정별로 비교했습니다. 재현: `python scripts/evaluate_search.py`
  (전체 결과: [docs/search_eval.md](docs/search_eval.md))

| 설정 | Hit@1 | Hit@5 | MRR@10 | 어휘 불일치 질문 Hit@1 |
|---|---|---|---|---|
| 단어 단위 / 본문만 | 0.526 | 0.674 | 0.589 | 0.133 |
| 단어 단위 / 제목·태그·본문 | 0.621 | 0.821 | 0.700 | 0.133 |
| 2글자 조각 / 본문만 | 0.863 | 0.916 | 0.882 | 0.333 |
| 2글자 조각 / 제목·본문 (태그 미색인) | 0.874 | 0.916 | 0.892 | 0.333 |
| **2글자 조각 / 제목·태그·본문 (배포 설정)** | **0.895** | **0.937** | **0.910** | **0.400** |

- 가장 큰 차이는 토크나이저에서 나왔습니다 (Hit@1 0.526 → 0.863). 조사 처리가 한국어 키워드 검색의 핵심이었습니다.
- 질문에 쓴 단어가 본문에 거의 없는 "어휘 불일치" 질문 15개에서는 최고 설정도 Hit@1 0.400에 그칩니다
  ("한글을 만든 임금" → 본문에는 "훈민정음"만 있음). 키워드 검색의 한계이고, 벡터 검색을 붙여 비교할 다음 과제입니다.
- **벡터·하이브리드 비교** ([docs/vector_eval.md](docs/vector_eval.md)): 임베딩 모델 3개(e5-small, e5-base, bge-m3)를 같은 평가셋으로 비교했습니다.
  bge-m3는 어휘 불일치 질문 Hit@5를 0.600 → 0.800으로 올렸고, BM25F와 합친 하이브리드가 전체 MRR 0.924로 가장 좋았습니다.
  다만 이득이 95문항 중 1~2문항 수준인 데 비해 2.3GB 모델을 서빙할 비용이 커서, 운영은 BM25F로 유지했습니다.
- 평가 질문과 정답은 말뭉치를 쓴 쪽이 만들어서 실제 사용자 질문보다 쉬울 수 있습니다. 절대값보다 설정 사이의 차이를 봐 주세요.
- 2025년 수치(P@5 0.90→0.95, MRR 0.741→0.787)는 다른 말뭉치·질문 약 20개·시대 라벨 기준 채점이어서 위 표와 직접 비교할 수 없습니다.

## 기술 스택

| 구분 | 사용 |
|---|---|
| 서버 | Python 3.12, Flask 3, flask-smorest (OpenAPI·Swagger UI), marshmallow (요청 검증) |
| 인증 | Flask-JWT-Extended (Bearer 토큰), werkzeug 비밀번호 해시 |
| DB | SQLAlchemy 2, Flask-Migrate (Alembic), Postgres (운영) / SQLite (로컬·테스트) |
| 파일 | 로컬 디스크(개발) / S3 호환 저장소(운영, boto3) |
| 배포 | Vercel Python 런타임, 또는 Dockerfile + gunicorn |
| 검색 | BM25F 직접 구현 (한글 2글자 조각 토크나이저, 필드 가중치), 평가 스크립트 |
| 생성 | Anthropic Claude (도구 호출로 구조화 출력), 인용 검증, 사용량 제한 |
| 테스트·CI | pytest 51개 (SQLite·Postgres 양쪽), 배포 후 확인용 스모크 테스트, GitHub Actions |

## 원본에서 바꾼 것

원본 코드를 다시 읽으며 찾은 문제와 이번에 고친 방법입니다.

| 원본(2025) | 문제 | 재구축(2026) |
|---|---|---|
| `user_id`를 요청 값으로 받음, 인증 없음 | 누구나 남의 기록을 읽고 지울 수 있음 | JWT 로그인. 사용자는 토큰에서 꺼내고, 남의 자료는 404 |
| 정답 여부(`is_correct`)를 클라이언트가 보냄 | 채점 결과를 조작할 수 있음 | 서버가 정답과 비교해 채점 |
| 예외 시 상태 코드 200 + `str(e)` | 실패를 성공으로 알리고 내부 메시지 노출 | 400·401·403·404·409·422·500 구분, 500은 내부 메시지 숨김 |
| CORS `*` + credentials 허용 | 아무 사이트에서나 호출 가능 | `CORS_ORIGINS` 환경 변수로 허용 출처만 |
| 요청마다 DB 연결 생성 | 연결 비용, 연결 누수 위험 | SQLAlchemy 연결 풀 + `pool_pre_ping` |
| 테이블을 바꾸는 `/alter-study-materials-table` 공개 API | 누구나 스키마 변경 가능 | 삭제. Alembic 마이그레이션으로 관리 |
| 파일을 서버 디스크에 저장, 원래 파일명 사용 | 재배포 시 유실, 경로 조작 위험 | S3 호환 저장소, UUID 키, 확장자·크기(10MB) 제한 |
| 기능별 동사형 URL 18개 (`/save-answer`, `/get-wrong-answers` …) | 일관성 없음 | 자원 중심 REST 경로로 정리 (아래 표) |
| 같은 조건의 배포 워크플로 2개, `.env` 커밋 이력 | 중복 배포, 비밀값 노출 | 테스트 워크플로 1개, 배포는 Vercel Git 연동, `.env` 제외 |
| 테스트 없음 | | pytest 51개 (권한 분리, 채점, 오답노트, 업로드, 오류 형식, 검색·적재 검증) |

## API

모든 `/api/*` 요청(회원가입·로그인 제외)은 `Authorization: Bearer <토큰>` 헤더가 필요합니다.

| 메서드 | 경로 | 설명 | 원본 대응 |
|---|---|---|---|
| POST | `/api/auth/register` | 회원가입 | (신규) |
| POST | `/api/auth/login` | 로그인, 토큰 발급 | (신규) |
| GET | `/api/auth/me` | 내 정보 | (신규) |
| GET | `/api/materials?type=&limit=` | 학습 자료 목록 | get-note-analysis |
| POST | `/api/materials` | 학습 자료 저장 | save-summary, save-note-ocr, save-note-analysis(-complete) |
| GET | `/api/materials/latest` | 가장 최근 자료 | get-latest-material-id |
| GET / PATCH / DELETE | `/api/materials/{id}` | 상세 / OCR 뒤 요약 채우기 / 삭제 | get-note-analysis-detail, delete-note-analysis |
| GET | `/api/questions?period=&limit=` | 시대별 문제 무작위 조회 (정답 제외) | (신규) |
| POST | `/api/questions` | 내 자료에 문제 저장 | save-question |
| GET | `/api/questions/{id}` | 문제 상세 (정답 제외) | (신규) |
| PUT | `/api/questions/{id}/explanation` | 해설 갱신 | update-question-explanation |
| POST | `/api/questions/{id}/answers` | 답 제출 → 서버 채점 | save-answer, save_wrong_answer |
| GET | `/api/wrong-notes` | 오답노트 목록 (최신순) | get-wrong-answers |
| GET | `/api/wrong-notes/next` | 다시 풀 오답 하나 | get-next-wrong-question |
| DELETE | `/api/wrong-notes/{answer_id}` | 오답 삭제 | delete-wrong-answer |
| POST | `/api/files/images`, `/api/files/audio` | 필기 이미지·음성 업로드 | upload-note-image, upload-tts-audio |
| GET | `/api/search?q=&k=&category=` | 한국사 문단 검색 (로그인 불필요) | Azure AI Search 대체 |
| GET | `/api/documents/{id}` | 문단 상세 | |
| POST | `/api/quiz/generate` | 검색 문단을 근거로 Claude가 문제 생성 | AI 문제 탭, 키워드 예상문제 |
| GET | `/api/health` | 상태 확인 (DB 연결 포함) | |

오류 응답 형식: `{"code": 404, "message": "학습 자료를 찾을 수 없습니다."}`

## 데이터 모델

```
users ─┬─< study_materials ──< questions (material_id 없음 = 공용 문제)
       └─< user_answers >──────┘
```

- `user_answers`에서 `is_correct = false`인 행이 오답노트입니다.
- 오답노트 조회(사용자 + 정답 여부 + 최신순)에 맞춰 `(user_id, is_correct, created_at)` 복합 인덱스를 두었습니다.
- 자료를 지우면 그 자료로 만든 문제와 풀이 기록도 함께 지워집니다 (`ON DELETE CASCADE`).

## 로컬 실행

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # 비워 두면 SQLite로 동작

flask --app app db upgrade      # 테이블 생성
flask --app app seed            # 공용 샘플 문제 12개
flask --app app run --debug     # http://127.0.0.1:5000/docs

pytest -q                       # 테스트 (메모리 SQLite)
TEST_DATABASE_URL="postgresql://..." pytest -q   # 같은 테스트를 실제 Postgres로
```

배포한 서버가 처음부터 끝까지 동작하는지는 스모크 테스트로 확인합니다. 문단 검색과, 임시 계정을 만들어 회원가입부터 채점, 오답노트, 권한 분리까지 19개 항목을 실제로 호출합니다.

```bash
python scripts/smoke_test.py https://<배포 주소>
```

## Vercel 배포

1. **Vercel 프로젝트**: 이 저장소를 Import 합니다. Flask는 자동 인식되고, 진입점은 `app.py`입니다.
2. **DB**: 프로젝트 Storage 탭에서 Neon(Postgres)을 연결하면 `DATABASE_URL`이 자동으로 들어갑니다.
3. **환경 변수**: `AUTO_MIGRATE=1`, 필요하면 `CORS_ORIGINS`와 `JWT_SECRET_KEY`.
   `JWT_SECRET_KEY`를 비워 두면 DB 접속 주소에서 서명 키를 파생합니다 (DB 비밀번호를 바꾸면 기존 토큰은 무효).
   `AUTO_MIGRATE=1`이면 서버가 처음 뜰 때 마이그레이션과 샘플 문제 입력을 스스로 처리합니다
   (Postgres advisory lock으로 인스턴스가 여러 개 떠도 한 번만 실행). 운영 DB 접속 정보를 로컬로 꺼낼 필요가 없습니다.
   문제 생성을 쓰려면 `ANTHROPIC_API_KEY`(비밀값으로 저장)도 넣습니다. 없으면 생성 API만 503을 돌려줍니다.
   파일 업로드까지 쓰려면 `STORAGE_BACKEND=s3`와 `S3_*`, `AWS_*` 값도 넣습니다.
   설정하지 않으면 업로드 API만 503을 돌려주고 나머지는 그대로 동작합니다.
4. **재배포**: 환경 변수를 바꾼 뒤 Redeploy 합니다.
5. `main`에 푸시하면 Vercel이 배포하고, GitHub Actions가 SQLite와 Postgres에서 테스트를 돌립니다.
6. 배포가 끝나면 `python scripts/smoke_test.py https://<배포 주소>`로 확인합니다.

일반 서버에 올릴 때는 `docker build -t khapi . && docker run -p 8000:8000 --env-file .env khapi`.

## 한계와 다음 단계

- **AI 처리 단계 없음**: 필기 인식·요약·문제 생성은 원본에서도 별도 구성이었고, 이 저장소에는 없습니다. 다음 단계로 문제 생성 API를 다시 붙일 계획입니다.
- **토큰 폐기 없음**: 로그아웃해도 토큰은 만료 전까지 유효합니다. 필요하면 리프레시 토큰과 차단 목록을 추가합니다.
- **요청 수 제한 없음**: 로그인 시도 제한이 아직 없습니다.
