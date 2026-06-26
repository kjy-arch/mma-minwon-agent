# MMA 민원 AI 처리 시스템

OpenRouter LLM 기반 멀티에이전트 민원 처리 시스템.  
[pixel-agents](https://github.com/pixel-agents-hq/pixel-agents) 픽셀 오피스와 연동하여 각 에이전트의 작업을 실시간으로 시각화합니다.

## 처리 흐름

```
민원 입력
  └─ 오케스트레이터 (LLM)
       ├─ classify_minwon   → 민원 분류 (카테고리, 긴급도, 처리가능 여부)
       ├─ search_laws        → 관련 법령 검색
       ├─ search_past_responses → 유사 사례 검색
       ├─ write_draft        → 답변 초안 작성 (LLM)
       └─ review_draft       → 초안 검수 (LLM) → 승인 or 재작성 요청
```

## 실행 조건

**Python 3.10 이상** 필요.

### 1. 패키지 설치

```bash
pip install -r requirements.txt
```

### 2. 환경 변수 설정

프로젝트 루트에 `.env` 파일을 만들고 아래 내용을 채웁니다.

```env
OPENROUTER_API_KEY=sk-or-v1-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
MODEL_NAME=google/gemini-2.5-flash
```

- `OPENROUTER_API_KEY`: [openrouter.ai](https://openrouter.ai) 에서 발급
- `MODEL_NAME`: 원하는 모델로 교체 가능 (OpenAI 호환 모델이면 모두 동작)

### 3. pixel-agents 서버 실행 (선택)

픽셀 오피스 시각화를 원하면 pixel-agents를 먼저 실행합니다.  
없어도 민원 처리 자체는 정상 동작합니다.

```bash
# pixel-agents가 설치된 디렉터리에서
node dist/cli.js --port 3100
```

또는 npx로:

```bash
npx pixel-agents --port 3100
```

### 4. 민원 서버 실행

```bash
python mma_server.py
```

브라우저에서 http://127.0.0.1:3200 접속.

## 화면 구성

| 영역 | 설명 |
|------|------|
| 왼쪽 70% | 픽셀 오피스 (pixel-agents 연동 시) |
| 오른쪽 | 민원 입력 + 처리 결과 |

## 에이전트 구성

| 세션 ID | 역할 | 방식 |
|---------|------|------|
| mma-orchestrator | 오케스트레이터 | LLM tool_call |
| mma-classify | 민원 분류 | 규칙 기반 |
| mma-laws | 법령 검색 | 키워드 매칭 |
| mma-past | 사례 검색 | 키워드 매칭 |
| mma-write | 초안 작성 | LLM |
| mma-review | 초안 검수 | LLM |

## 파일 구조

```
mma-minwon-agent/
├── mma_server.py          # 웹 서버 (포트 3200)
├── main.py                # CLI 실행용
├── requirements.txt
├── .env                   # ← 직접 생성 필요 (API 키)
├── agents/
│   ├── orchestrator.py    # LLM 오케스트레이터
│   ├── tools.py           # 5개 도구 구현
│   ├── classifier.py
│   ├── writer.py
│   ├── reviewer.py
│   └── searcher.py
├── utils/
│   ├── pixel_reporter.py  # pixel-agents 연동
│   └── models.py
└── data/
    ├── mock_laws.json      # 모의 법령 DB
    └── mock_past_responses.json  # 모의 사례 DB
```
