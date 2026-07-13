# MMA 민원 AI 처리 시스템

OpenRouter LLM 기반 멀티에이전트 민원 처리 시스템.
민원을 **분류 → 법령검색 → 사례검색 → 초안작성 → 검수**의 5단계로 처리해 공식 답변 초안을 생성한다.

이 저장소는 같은 처리 규칙을 두 가지 레이어로 구현한다.

| 레이어 | 구현 | 실행 방식 |
|--------|------|----------|
| **Python 파이프라인** | `agents/` + `main.py`·`app.py`·`mma_server.py` | OpenRouter API의 LLM tool-calling 루프 |
| **Claude Code 하네스** | `.claude/` (에이전트 5종 + 스킬 3종) | Claude Code 에이전트 팀 협업 ([harness-100 #82](https://github.com/revfactory/harness-100) report-generator 패턴 적용) |

두 레이어는 동일한 데이터(`data/`)와 동일한 규칙(부처·유형 enum, 검색 방식, 재작성 최대 2회)을 공유한다.

## 구성 목적

1. **AI 에이전트 업무 처리 구조의 설계** — 민원 답변이라는 실제 행정 업무를 "입력(민원 접수) → 처리(분류·근거 수집·초안 작성) → 검증(4축 검수 + 교차 대조) → 출력(최종 답변 + 상태 판정)" 흐름으로 분해하고, 각 단계를 전문 에이전트에게 맡기는 구조를 설계한다.
2. **검증 가능한 품질 게이트** — 답변 초안이 민원인에게 나가기 전에 반드시 독립 검수자를 통과하게 하고(🔴 발견 시 재작성 최대 2회), 인용 법령을 원본 DB와 대조해 근거 없는 답변을 차단한다.
3. **패턴의 이식 검증** — [harness-100](https://github.com/revfactory/harness-100) 82번(report-generator)의 멀티에이전트 패턴(팀 + 교차검증 루프)이 전혀 다른 도메인(민원 처리)에 이식 가능한지를 실제 데이터로 검증한다.
4. **규칙의 이중 구현** — 같은 업무 규칙을 Python 코드(LLM tool-calling)와 Claude Code 하네스(마크다운 명세) 두 방식으로 구현해, 업무 명세가 구현 기술과 분리될 수 있음을 보인다.

## 입력 → 처리 → 검증 → 출력

```
[입력]              [처리]                            [검증]                        [출력]
민원 원문/xlsx  →  분류 ──┬─ 법령검색 ─┐                                       ┌ approved
                  (관문)   └─ 사례검색 ─┴─→ 초안작성 → 검수(4축 + 원본DB 대조) ─┼ revision_needed
00_input.md        01       02        03      04         05    🔴→재작성(최대2회) └ not_processable
                    └─ is_processable=false → 조기 종료 ───────────────────────→ (사유 + 대안 경로 안내)
```

| 단계 | 무엇을 하는가 | 설계 의도 |
|------|-------------|----------|
| **입력** | xlsx/자유 텍스트를 HTML 디코딩 후 `_workspace/{민원ID}/00_input.md`로 정규화 | 출처와 무관하게 모든 에이전트가 동일한 표준 입력만 보게 한다 |
| **처리** | ① 판단(분류·처리가능 관문) → ② 근거 수집(법령‖사례 **병렬**) → ③ 생성(초안) | 책임을 분리하고 단계마다 데이터를 좁힌다: 원문 → 키워드 2~5개 → 근거 법령·사례 → 200~400자 답변 |
| **검증** | 독립 검수자가 4축(tone·accuracy·evidence·completeness) 판정 + 인용 법령을 원본 DB와 자구 대조 + 🔴 발견 시 재작성 루프(최대 2회) | 작성자와 검토자를 분리하고, 검증 실패 시의 경로(루프백·상한·정직한 실패 보고)까지 정의한다 |
| **출력** | 상태 3종(approved/revision_needed/not_processable) + 최종 답변 + `00→05` 산출물 체인 | 답변문만이 아니라 판정 근거를 파일 단위로 역추적할 수 있는 감사 가능한 출력을 남긴다 |

이 흐름이 실제 데이터로 실행된 증빙은 [examples/sample_run/](examples/sample_run/)에 있다
(정상 경로 000002: 00→05 전체 / 조기 종료 경로 000029: 00→01에서 종료).

## 처리 흐름

```
민원 입력
  └─ 오케스트레이터 (LLM)
       ├─ classify_minwon        → 민원 분류 (부처, 유형, 복잡도, 처리가능 여부)
       ├─ search_laws            → 관련 법령 검색 (키워드 매칭)
       ├─ search_past_responses  → 유사 사례 검색 (키워드 매칭)
       ├─ write_draft            → 답변 초안 작성 (LLM)
       ├─ review_draft           → 초안 검수 (LLM) → 승인 or 재작성 요청 (최대 2회)
       └─ finish                 → 최종 상태 확정
```

오케스트레이터(`agents/orchestrator.py`)는 단계를 하드코딩하지 않는다. LLM이 6개 도구(`agents/tools.py`의 `TOOL_SCHEMAS`)를 tool-calling으로 자율 선택하며, 어떤 도구를 언제 몇 번 쓸지(재검색·재작성 포함)를 스스로 결정한다. 무한루프 방지를 위해 반복은 25회로 제한된다.

- **처리불가 민원**(정치적 의견·비방 등)은 분류 단계에서 `is_processable=false` 판정 후 즉시 종료된다
- **검수 반려** 시 피드백을 포함해 재작성하며, 2회 실패하면 `revision_needed`로 종료된다
- 최종 상태: `approved` / `revision_needed` / `not_processable` / `error`

### 에이전트 구성

| 역할 | 구현 | 방식 |
|------|------|------|
| 오케스트레이터 | `agents/orchestrator.py` `run()` | LLM tool-calling 루프 |
| 민원 분류 | `agents/sub_agents.py` `classify()` | LLM (JSON 출력) |
| 법령 검색 | `agents/tools.py` `_search_laws_db()` | 키워드 교집합 스코어링, 상위 3건 (LLM 미사용) |
| 사례 검색 | `agents/tools.py` `_search_past_db()` | 유형 일치·제목 키워드 매칭, 상위 2건 (LLM 미사용) |
| 초안 작성 | `agents/sub_agents.py` `write_draft()` | LLM (격식체 200~400자, 법령 인용) |
| 초안 검수 | `agents/sub_agents.py` `review_draft()` | LLM (4축 판정: tone·accuracy·evidence·completeness) |

모든 LLM 호출은 `.env`의 `MODEL_NAME` 단일 모델을 사용한다.

## 설치 및 설정

**Python 3.10 이상** 필요.

### 1. 패키지 설치

```bash
pip install -r requirements.txt
```

의존성: `openai`(OpenRouter 호환 클라이언트), `openpyxl`(엑셀 읽기), `python-dotenv`, `streamlit`(웹 UI).

### 2. 환경 변수 설정

프로젝트 루트에 `.env` 파일을 만들고 아래 내용을 채운다.

```env
OPENROUTER_API_KEY=sk-or-v1-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
MODEL_NAME=google/gemini-2.5-flash
```

- `OPENROUTER_API_KEY`: [openrouter.ai](https://openrouter.ai) 에서 발급
- `MODEL_NAME`: 원하는 모델로 교체 가능 (OpenAI 호환 tool-calling 지원 모델이면 동작)

## 실행 방법 (진입점 3종)

### 1) CLI 배치 처리 — `main.py`

```bash
python main.py                 # data/minwon_data.xlsx 전체(40건) 처리
python main.py --id 000002     # ID에 해당 문자열이 포함된 민원만
python main.py --limit 3       # 처음 3건만
python main.py --output out.json  # 결과 파일명 지정 (기본 results.json)
```

각 tool 호출을 실시간 출력하고, 완료 후 상태별 집계(승인/수정필요/불가/오류)를 표시한다.

### 2) Streamlit 웹 UI — `app.py`

```bash
streamlit run app.py
```

엑셀 업로드/선택 후 민원별 처리 과정을 카드 형태로 확인할 수 있다.

### 3) HTML 리포트 — `report.py`

```bash
python report.py    # results.json → report.html
```

`main.py` 실행 결과를 상태 배지·통계 카드가 있는 정적 HTML로 변환한다.

## 데이터

| 파일 | 구조 |
|------|------|
| `data/minwon_data.xlsx` | 민원 40건. 3컬럼(민원신청번호/제목/내용), HTML 엔티티 인코딩 → `utils/excel_reader.py`가 디코딩 |
| `data/mock_laws.json` | 모의 법령 DB 10건: `{id(L001~), title, article, content, keywords[]}` |
| `data/mock_past_responses.json` | 모의 과거 답변 DB 10건: `{id(PR001~), title, category, summary}` |

### 출력 — `results.json`

민원별 처리 결과 배열 (대화 기록 `messages`는 용량 문제로 저장 시 제외):

```json
{
  "id": "1xx-xxxx-000002",
  "title": "...",
  "status": "approved | revision_needed | not_processable | error",
  "final_draft": "최종 답변문",
  "reason": "처리불가/수정필요 사유",
  "steps": [{"tool": "classify_minwon", "args": {}, "result": {}}]
}
```

## Claude Code 하네스 (`.claude/`)

Python 파이프라인과 동일한 업무를 Claude Code **에이전트 팀 + 교차검증 루프** 패턴으로 수행하는 하네스.
[harness-100](https://github.com/revfactory/harness-100)의 82번 과제(report-generator)의 구조(전문 에이전트 팀 + 오케스트레이터 스킬 + 검증 루프 + 확장 스킬)를 민원 처리 업무에 맞게 이식했다.

### 구조

```
.claude/
├── agents/
│   ├── minwon-classifier.md   — 분류가: 부처·유형·복잡도·처리가능 판정
│   ├── law-searcher.md        — 법령검색가: mock_laws.json 키워드 매칭 top3
│   ├── case-searcher.md       — 사례검색가: mock_past_responses.json 매칭 top2
│   ├── draft-writer.md        — 초안작성가: 격식체 200~400자, 법령 인용 필수
│   └── response-reviewer.md   — 검수자(QA): 4축 체크 + 정합성 매트릭스 + 재작성 지시
├── skills/
│   ├── minwon-processor/          — 오케스트레이터 스킬 (팀 조율·모드 분기·에러핸들링)
│   ├── minwon-classification-guide/ — 분류 기준 가이드 (classifier 확장)
│   └── official-reply-style/      — 공식 답변 문체 가이드 (writer·reviewer 확장)
└── CLAUDE.md
```

### 워크플로우

| 순서 | 작업 | 담당 | 의존 |
|------|------|------|------|
| 1 | 민원 분류 | classifier | 없음 |
| 2a | 법령 검색 | law-searcher | 작업 1 (**2b와 병렬**) |
| 2b | 사례 검색 | case-searcher | 작업 1 (**2a와 병렬**) |
| 3 | 초안 작성 | draft-writer | 작업 2a, 2b |
| 4 | 검수 | response-reviewer | 작업 3 |

- 검수자가 🔴 필수 수정을 발견하면 초안작성가에게 재작성을 요청하고 재검수한다 (최대 2회 — Python 파이프라인과 동일 규칙)
- 분류 단계에서 처리불가 판정 시 즉시 조기 종료한다
- 산출물은 민원별로 `_workspace/{민원ID}/`에 `00_input` → `01_classification` → `02_laws` → `03_cases` → `04_draft` → `05_review` 순번 파일로 남는다

### 사용법

Claude Code에서 이 저장소를 열고:

```
/minwon-processor 민원 1xx-xxxx-000002 처리해줘
```

또는 자연어로 "이 민원 답변 초안 작성해줘", "xlsx에서 3건 배치 처리해줘", "이 초안 검수만 해줘" 등으로 요청한다. 요청 범위에 따라 풀 파이프라인/분류만/검수만/작성만 모드로 자동 분기한다.

### 하네스 테스트 결과

실제 민원 2건으로 하네스를 실행해 검증했다. 전체 산출물은 [examples/sample_run/](examples/sample_run/) 참조.

| 테스트 | 민원 | 결과 |
|--------|------|------|
| 정상 흐름 | 1xx-xxxx-000002 (자가차량 출장비 유가 기준) | 5단계 통과, L003·PR001 매칭, 초안 301자, 검수 4축 전부 ✅ → **approved** |
| 처리불가 흐름 | 1xx-xxxx-000029 (장관 후보자 지명철회 청원) | 분류에서 is_processable=false → 후속 단계 미실행 **조기 종료** → not_processable |

검수자는 초안이 인용한 법령을 원본 DB와 자구 대조하고, "규정에 없는 내용을 조문처럼 포장했는지"까지 검증했다 (🟡 권장 수정 1건 기록, 🔴 없음 — 재작성 루프는 이번 실행에서 발동 조건이 없어 미관측).

## 파일 구조

```
mma-minwon-agent/
├── main.py                # CLI 배치 처리 (--id/--limit/--output)
├── app.py                 # Streamlit 웹 UI
├── report.py              # results.json → report.html 변환
├── requirements.txt
├── .env                   # ← 직접 생성 필요 (API 키)
├── agents/
│   ├── orchestrator.py    # LLM 오케스트레이터 (tool-calling 루프)
│   ├── tools.py           # 6개 도구 스키마 + 실행 디스패처 + DB 검색
│   ├── sub_agents.py      # LLM 서브에이전트 3종 (분류·작성·검수)
│   ├── classifier.py      # (레거시 — 현재 파이프라인 미사용)
│   ├── searcher.py        # (레거시)
│   ├── writer.py          # (레거시)
│   └── reviewer.py        # (레거시)
├── utils/
│   ├── excel_reader.py    # minwon_data.xlsx 로더 (HTML 엔티티 디코딩)
│   └── models.py          # 데이터클래스 (MinwonInput 등)
├── data/
│   ├── minwon_data.xlsx           # 실제 민원 40건
│   ├── mock_laws.json             # 모의 법령 DB
│   └── mock_past_responses.json   # 모의 과거 답변 DB
├── .claude/               # Claude Code 하네스 (위 참조)
└── examples/
    └── sample_run/        # 하네스 실행 테스트 산출물 (민원 2건)
```

`agents/classifier.py`·`searcher.py`·`writer.py`·`reviewer.py`는 초기 고정 순차 파이프라인의 잔재로, 현재 오케스트레이터 경로에서는 사용되지 않는다.
