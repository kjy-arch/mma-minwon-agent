"""
6개 Tool 스키마 정의 + execute() 디스패처
오케스트레이터 LLM이 이 도구들을 자율적으로 선택·호출합니다.
"""
import json
from openai import OpenAI

# ── Tool 스키마 (OpenAI function calling 형식) ──────────────────
TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "classify_minwon",
            "description": (
                "민원을 분석하여 담당 부처, 유형, 복잡도, 키워드, 처리 가능 여부를 분류합니다. "
                "반드시 가장 먼저 호출해야 합니다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "민원 제목"},
                    "content": {"type": "string", "description": "민원 본문 (최대 1000자)"},
                },
                "required": ["title", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_laws",
            "description": (
                "키워드로 관련 법령·규정을 검색합니다. "
                "복잡한 민원은 키워드를 바꿔 여러 번 호출할 수 있습니다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "keywords": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "검색할 키워드 목록 (2~5개 권장)",
                    }
                },
                "required": ["keywords"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_past_responses",
            "description": "유사한 과거 민원 답변 사례를 검색합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "description": "민원 유형 (예: 수당/여비, 임용/인사)"},
                    "keywords": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "검색 키워드",
                    },
                },
                "required": ["category", "keywords"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_draft",
            "description": (
                "수집된 법령·과거 답변을 바탕으로 민원 답변 초안을 작성합니다. "
                "검수 실패 시 feedback을 포함해 다시 호출할 수 있습니다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "minwon_title": {"type": "string"},
                    "minwon_content": {"type": "string", "description": "민원 본문 (최대 800자)"},
                    "department": {"type": "string", "description": "담당 부처"},
                    "category": {"type": "string", "description": "민원 유형"},
                    "laws_context": {"type": "string", "description": "참고할 법령 내용 요약"},
                    "past_context": {"type": "string", "description": "참고할 과거 답변 요약"},
                    "feedback": {
                        "type": "string",
                        "description": "검수 Agent의 수정 피드백 (재작성 시에만 포함)",
                    },
                },
                "required": [
                    "minwon_title", "minwon_content",
                    "department", "category",
                    "laws_context", "past_context",
                ],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "review_draft",
            "description": (
                "작성된 답변 초안의 말투·정확성·근거를 검수합니다. "
                "승인(approved=true) 또는 수정 피드백(approved=false)을 반환합니다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "draft": {"type": "string", "description": "검수할 답변 초안"},
                    "minwon_title": {"type": "string"},
                    "minwon_content": {"type": "string", "description": "원본 민원 본문 (최대 400자)"},
                },
                "required": ["draft", "minwon_title", "minwon_content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": (
                "민원 처리를 완료하고 최종 결과를 저장합니다. "
                "반드시 파이프라인 마지막에 호출해야 합니다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["approved", "revision_needed", "not_processable"],
                        "description": "최종 처리 결과",
                    },
                    "final_draft": {
                        "type": "string",
                        "description": "최종 답변문 (approved / revision_needed 시 필수)",
                    },
                    "reason": {
                        "type": "string",
                        "description": "처리 결과 사유 (not_processable 또는 revision_needed 시 필수)",
                    },
                },
                "required": ["status"],
            },
        },
    },
]


# ── DB 검색 헬퍼 (LLM 없이 순수 Python) ────────────────────────
def _search_laws_db(laws_db: list[dict], keywords: list[str]) -> list[dict]:
    scored: list[tuple[int, dict]] = []
    kw_set = set(keywords)
    for law in laws_db:
        score = len(kw_set & set(law.get("keywords", [])))
        if score > 0:
            scored.append((score, law))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [law for _, law in scored[:3]]


def _search_past_db(responses_db: list[dict], category: str, keywords: list[str]) -> list[dict]:
    results = []
    for r in responses_db:
        if r.get("category") == category or any(kw in r["title"] for kw in keywords):
            results.append(r)
    return results[:2]


# ── Tool 실행 디스패처 ──────────────────────────────────────────
def execute(
    name: str,
    args: dict,
    *,
    client: OpenAI,
    model: str,
    laws_db: list[dict],
    responses_db: list[dict],
) -> dict:
    """오케스트레이터가 tool_call을 받으면 여기로 라우팅됩니다."""
    from agents import sub_agents  # 순환 import 방지

    if name == "classify_minwon":
        return sub_agents.classify(client, model, args["title"], args["content"])

    elif name == "search_laws":
        found = _search_laws_db(laws_db, args["keywords"])
        return {"count": len(found), "laws": found}

    elif name == "search_past_responses":
        found = _search_past_db(responses_db, args.get("category", ""), args.get("keywords", []))
        return {"count": len(found), "responses": found}

    elif name == "write_draft":
        return sub_agents.write_draft(
            client, model,
            minwon_title=args["minwon_title"],
            minwon_content=args["minwon_content"],
            department=args["department"],
            category=args["category"],
            laws_context=args["laws_context"],
            past_context=args["past_context"],
            feedback=args.get("feedback"),
        )

    elif name == "review_draft":
        return sub_agents.review_draft(
            client, model,
            draft=args["draft"],
            minwon_title=args["minwon_title"],
            minwon_content=args["minwon_content"],
        )

    elif name == "finish":
        return args  # 그대로 반환, orchestrator가 종료 신호로 사용

    else:
        return {"error": f"알 수 없는 tool: {name}"}
