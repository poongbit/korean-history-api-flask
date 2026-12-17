# 2025 원본에서 바꾼 것

원본 API([ms-project2nd/korean_history_api, legacy-2025 브랜치](https://github.com/ms-project2nd/korean_history_api/tree/legacy-2025))를 다시 읽으며 찾은 문제와 고친 방법.

| 원본(2025) | 문제 | 재구축(2026) |
|---|---|---|
| `user_id`를 요청 값으로 받음, 인증 없음 | 누구나 남의 기록을 읽고 지울 수 있음 | JWT 로그인. 남의 자료는 404 |
| 정답 여부(`is_correct`)를 클라이언트가 보냄 | 채점 결과를 조작할 수 있음 | 서버가 채점 |
| 예외 시 상태 코드 200 + `str(e)` | 실패를 성공으로 알리고 내부 메시지 노출 | 상태 코드 구분, 500은 내부 메시지 숨김 |
| CORS `*` + credentials 허용 | 아무 사이트에서나 호출 가능 | `CORS_ORIGINS`로 허용 출처만 |
| 요청마다 DB 연결 생성 | 연결 비용, 누수 위험 | SQLAlchemy 연결 풀 |
| 테이블을 바꾸는 공개 API | 누구나 스키마 변경 가능 | 삭제, Alembic 마이그레이션 |
| 파일을 서버 디스크에 원래 이름으로 저장 | 재배포 시 유실, 경로 조작 위험 | S3 호환 저장소, UUID 키, 확장자·크기 제한 |
| 동사형 URL 18개 (`/save-answer` …) | 일관성 없음 | 자원 중심 REST |
| 배포 워크플로 중복, `.env` 커밋 이력 | 중복 배포, 비밀값 노출 | 테스트 워크플로 1개, `.env` 제외 |
| Azure AI Search에 `tags`를 `"['a', 'b']"` 문자열로 적재 | 배열 필드가 의도대로 색인되지 않았을 가능성 | 적재 시 형식 검사, 적재 직후 배열인지 확인 |
| 테스트 없음 | | pytest 51개 |

## 원본 엔드포인트 대응

| 원본 | 재구축 |
|---|---|
| save-summary, save-note-ocr, save-note-analysis(-complete) | `POST /api/materials`, `PATCH /api/materials/{id}` |
| get-note-analysis, get-note-analysis-detail, get-latest-material-id | `GET /api/materials`, `/{id}`, `/latest` |
| delete-note-analysis | `DELETE /api/materials/{id}` |
| save-question, update-question-explanation | `POST /api/questions`, `PUT /api/questions/{id}/explanation` |
| save-answer, save_wrong_answer | `POST /api/questions/{id}/answers` (서버 채점) |
| get-wrong-answers, get-next-wrong-question, delete-wrong-answer | `GET /api/wrong-notes`, `/next`, `DELETE /{id}` |
| upload-note-image, upload-tts-audio | `POST /api/files/images`, `/audio` |
| (Azure AI Search) | `GET /api/search` |
| (AI 문제 탭, 키워드 예상문제) | `POST /api/quiz/generate` |
