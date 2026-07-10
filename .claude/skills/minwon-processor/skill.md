---
name: minwon-processor
description: "민원을 에이전트 팀이 협업하여 분류→법령검색→사례검색→초안작성→검수까지 한 번에 처리하는 풀 파이프라인. '민원 처리해줘', '민원 답변 초안 작성', '이 민원 분류해줘', '민원 답변 검수해줘', 'xlsx 민원 배치 처리' 등 민원 답변 업무 전반에 이 스킬을 사용한다. 기존 분류 결과나 초안이 있는 경우에도 해당 단계부터 지원한다. 단, 실제 민원 시스템 연동, 민원인 개인정보 처리, 답변 자동 발송은 이 스킬의 범위가 아니다."
---

# Minwon Processor — 민원 처리 풀 파이프라인

민원의 분류→법령검색→사례검색→초안작성→검수를 에이전트 팀이 협업하여 한 번에 처리한다.
Python 파이프라인(`agents/orchestrator.py`)과 동일한 처리 규칙을 Claude Code 에이전트 팀으로 수행하는 하네스다.

## 실행 모드

**에이전트 팀** — 5명이 SendMessage로 직접 통신하며 교차 검증한다.

## 에이전트 구성

| 에이전트 | 파일 | 역할 | 타입 |
|---------|------|------|------|
| minwon-classifier | `.claude/agents/minwon-classifier.md` | 부처·유형·복잡도·처리가능 판정 | general-purpose |
| law-searcher | `.claude/agents/law-searcher.md` | 법령 DB 검색, 인용문 가공 | general-purpose |
| case-searcher | `.claude/agents/case-searcher.md` | 과거 답변 사례 검색 | general-purpose |
| draft-writer | `.claude/agents/draft-writer.md` | 격식체 답변 초안 작성 | general-purpose |
| response-reviewer | `.claude/agents/response-reviewer.md` | 4축 검수, 교차 검증, 재작성 지시 | general-purpose |

## 워크플로우

### Phase 1: 준비 (오케스트레이터 직접 수행)

1. 사용자 입력에서 추출한다:
    - **민원 원문**: 직접 입력 텍스트 또는 `data/minwon_data.xlsx`의 민원 ID/건수
    - **처리 범위**: 단건 / 배치(N건) / 특정 단계만
    - **기존 자료** (선택): 이미 있는 분류 결과, 초안
2. `_workspace/{민원ID}/` 디렉토리를 프로젝트 루트에 생성한다 (배치 시 민원별로 분리)
3. 민원 원문을 정리하여 `_workspace/{민원ID}/00_input.md`에 저장한다
    - xlsx에서 읽을 때는 HTML 엔티티 디코딩이 필요하다 (`utils/excel_reader.py`와 동일 처리)
4. 기존 자료가 있으면 해당 파일 위치에 복사하고 그 단계를 건너뛴다
5. 요청 범위에 따라 **실행 모드를 결정**한다 (아래 "작업 규모별 모드" 참조)

### Phase 2: 팀 구성 및 실행

| 순서 | 작업 | 담당 | 의존 | 산출물 |
|------|------|------|------|--------|
| 1 | 민원 분류 | classifier | 없음 | `01_classification.md` |
| 2a | 법령 검색 | law-searcher | 작업 1 | `02_laws.md` |
| 2b | 사례 검색 | case-searcher | 작업 1 | `03_cases.md` |
| 3 | 초안 작성 | draft-writer | 작업 2a, 2b | `04_draft.md` |
| 4 | 검수 | response-reviewer | 작업 3 | `05_review.md` |

작업 2a(법령)와 2b(사례)는 **병렬 실행**한다. 둘 다 작업 1(분류)에만 의존한다.

**조기 종료**: 작업 1에서 `is_processable=false` 판정 시 작업 2~4를 실행하지 않고 즉시 `not_processable`로 종료한다. 종료 사유는 `01_classification.md`의 판정 사유를 그대로 사용한다.

**팀원 간 소통 흐름:**
- classifier 완료 → law-searcher·case-searcher에게 유형+키워드 전달, draft-writer에게 핵심 질문 전달
- law-searcher 완료 → draft-writer에게 인용 제안 전달
- case-searcher 완료 → draft-writer에게 답변 방향 전달
- draft-writer 완료 → reviewer에게 초안 전문 전달
- reviewer는 01~04 전체를 교차 검증. 🔴 발견 시 draft-writer에게 SendMessage로 재작성 요청 → 재작성 → 재검수 (**최대 2회**, Python 파이프라인과 동일 규칙)

### Phase 3: 통합 및 최종 보고

1. `_workspace/{민원ID}/` 내 산출물을 확인한다
2. 최종 상태를 확정한다: **approved**(검수 통과) / **revision_needed**(2회 재작성 후에도 미통과 — 최선의 초안 유지) / **not_processable**(처리불가)
3. 사용자에게 보고한다: 최종 상태, 최종 답변문(해당 시), 재작성 루프 발생 여부, 산출물 파일 목록

## 작업 규모별 모드

| 사용자 요청 패턴 | 실행 모드 | 투입 에이전트 |
|----------------|----------|-------------|
| "이 민원 처리해줘" (원문 제공) | **풀 파이프라인** | 5명 전원 |
| "xlsx에서 N건 처리해줘" | **배치 모드** | 민원별로 풀 파이프라인 반복 |
| "이 민원 분류만 해줘" | **분류 모드** | classifier 단독 |
| "이 초안 검수해줘" (초안 제공) | **검수 모드** | reviewer 단독 |
| "분류는 이거야, 답변 써줘" (분류 제공) | **작성 모드** | law/case-searcher + writer + reviewer |

**기존 파일 활용**: 사용자가 분류 결과·초안 등 기존 자료를 제공하면 해당 단계를 건너뛴다.

## 데이터 전달 프로토콜

| 전략 | 방식 | 용도 |
|------|------|------|
| 파일 기반 | `_workspace/{민원ID}/` 디렉토리 | 주요 산출물 저장 및 공유 |
| 메시지 기반 | SendMessage | 핵심 정보 전달, 재작성 요청 |

파일명 컨벤션: `{순번}_{산출물}.md` (00_input → 01_classification → 02_laws → 03_cases → 04_draft → 05_review)

## 에러 핸들링

| 에러 유형 | 전략 |
|----------|------|
| 처리불가 민원 (is_processable=false) | 즉시 not_processable 종료, 사유 보고 (후속 단계 미실행) |
| 법령 미매칭 (대안 키워드 포함 0건) | 일반 안내 형식으로 초안 작성, "법령 근거 미확보" 명시 |
| 사례 미매칭 | 법령 근거만으로 초안 작성 (사례는 선택 자료) |
| xlsx 읽기 실패 | 파일 경로·형식 확인 후 재시도, 실패 시 민원 원문 직접 입력 요청 |
| 에이전트 실패 | 1회 재시도 → 실패 시 해당 산출물 없이 진행, 최종 보고에 누락 명시 |
| 검수에서 🔴 발견 | draft-writer에 재작성 요청 → 재검수 (최대 2회), 초과 시 revision_needed 확정 |

## 테스트 시나리오

### 정상 흐름
**프롬프트**: "민원 1xx-xxxx-000002 (자가차량 출장비 유가기준) 처리해줘"
**기대 결과**:
- 분류: 인사혁신처 / 수당·여비 / 단순 / 처리가능
- 법령: L003 공무원 여비규정 제5조 매칭
- 사례: PR001 자가차량 출장비 유가 기준 매칭
- 초안: 격식체 200~400자, 여비규정 인용, "일반 휘발유 기준" 답변
- 검수: 4축 통과, approved

### 처리불가 흐름
**프롬프트**: "민원 1xx-xxxx-000029 (장관 후보자 지명철회 촉구) 처리해줘"
**기대 결과**:
- 분류: is_processable=false (정치적 의견)
- 법령·사례·초안·검수 단계 미실행 (조기 종료)
- 최종 상태 not_processable + 사유 보고

### 법령 미매칭 흐름
**프롬프트**: "민원 1xx-xxxx-000001 (절판 간행물 구매 문의) 처리해줘"
**기대 결과**:
- 분류: 처리가능이나 법령 DB에 매칭 키워드 없음
- 초안: 일반 안내 형식 + 소관 부서 확인 안내
- 검수 보고서에 "법령 근거 미확보" 기록

## 에이전트별 확장 스킬

| 확장 스킬 | 경로 | 대상 에이전트 | 역할 |
|----------|------|-------------|------|
| minwon-classification-guide | `.claude/skills/minwon-classification-guide/skill.md` | minwon-classifier | 부처·유형 판정 기준, 경계 사례, 키워드 추출 요령 |
| official-reply-style | `.claude/skills/official-reply-style/skill.md` | draft-writer, response-reviewer | 격식체 규칙, 답변 구조, 법령 인용 형식 |
