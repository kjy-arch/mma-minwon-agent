# Minwon Processor Harness

민원의 분류→법령검색→사례검색→초안작성→검수를 에이전트 팀이 협업하여 처리하는 하네스.
Python 파이프라인(`agents/orchestrator.py`)과 동일한 처리 규칙(enum·검색 방식·재작성 최대 2회)을 Claude Code 에이전트 팀으로 수행한다.

## 구조

```
.claude/
├── agents/
│   ├── minwon-classifier.md   — 민원 분류 (부처·유형·복잡도·처리가능 판정)
│   ├── law-searcher.md        — 법령 검색 (mock_laws.json 키워드 매칭 top3)
│   ├── case-searcher.md       — 사례 검색 (mock_past_responses.json 매칭 top2)
│   ├── draft-writer.md        — 초안 작성 (격식체 200~400자, 법령 인용)
│   └── response-reviewer.md   — 검수 (4축 체크 + 교차 검증 + 재작성 지시)
├── skills/
│   ├── minwon-processor/
│   │   └── skill.md           — 오케스트레이터 (팀 조율, 워크플로우, 에러핸들링)
│   ├── minwon-classification-guide/
│   │   └── skill.md           — 분류 기준 가이드 (classifier 확장)
│   └── official-reply-style/
│       └── skill.md           — 공식 답변 문체 가이드 (writer·reviewer 확장)
└── CLAUDE.md                  — 이 파일
```

## 사용법

`/minwon-processor` 스킬을 트리거하거나, "이 민원 처리해줘" 같은 자연어로 요청한다.
민원은 원문 직접 입력 또는 `data/minwon_data.xlsx`의 민원 ID로 지정한다.

## 산출물

민원별로 `_workspace/{민원ID}/` 디렉토리에 저장된다:
- `00_input.md` — 민원 원문 정리
- `01_classification.md` — 분류 결과 (처리불가 시 여기서 종료)
- `02_laws.md` — 법령 검색 결과
- `03_cases.md` — 유사 사례 검색 결과
- `04_draft.md` — 답변 초안 (재작성 이력 포함)
- `05_review.md` — 검수 보고서 (4축 체크 + 정합성 매트릭스)

최종 상태: **approved**(검수 통과) / **revision_needed**(2회 재작성 후 미통과) / **not_processable**(처리불가)

## Python 파이프라인과의 관계

| 하네스 에이전트 | Python 대응 |
|----------------|------------|
| minwon-classifier | `agents/sub_agents.py` `classify()` |
| law-searcher | `agents/tools.py` `_search_laws_db()` |
| case-searcher | `agents/tools.py` `_search_past_db()` |
| draft-writer | `agents/sub_agents.py` `write_draft()` |
| response-reviewer | `agents/sub_agents.py` `review_draft()` |
| minwon-processor 스킬 | `agents/orchestrator.py` `run()` |

하네스는 Python 코드를 실행하지 않고 동일한 규칙을 에이전트 팀이 직접 수행한다.
데이터(`data/*.json`, `data/minwon_data.xlsx`)는 두 레이어가 공유한다.
