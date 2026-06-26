"""
서브 에이전트 3종 — 오케스트레이터의 tool_call에 의해 호출됩니다.
각각 LLM 호출 1회로 결과를 dict로 반환합니다.
"""
import json
from openai import OpenAI

# ── 분류 Agent ──────────────────────────────────────────────────
_CLASSIFY_SYSTEM = """당신은 대한민국 정부 민원 분류 전문가입니다.
민원을 분석해 아래 JSON을 반환하세요. 다른 텍스트 없이 JSON만 출력합니다.

{
  "department": "담당 부처 (인사혁신처|행정안전부|고용노동부|국방부|기타)",
  "category": "유형 (수당/여비|임용/인사|시험/자격|휴직/병가|민원/건의|시스템/행정|기타)",
  "complexity": "단순 또는 복잡",
  "keywords": ["핵심키워드1", "핵심키워드2"],
  "is_processable": true,
  "reason": "is_processable=false일 때만 사유 작성"
}

is_processable=false 기준: 정치적 의견, 단순 불만·항의, 특정인 비방 등 행정 처리 불가 민원"""


def classify(client: OpenAI, model: str, title: str, content: str) -> dict:
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": _CLASSIFY_SYSTEM},
            {"role": "user", "content": f"제목: {title}\n본문: {content[:1000]}"},
        ],
        response_format={"type": "json_object"},
        temperature=0.1,
    )
    result = json.loads(response.choices[0].message.content)
    return {
        "department": result.get("department", "기타"),
        "category": result.get("category", "기타"),
        "complexity": result.get("complexity", "단순"),
        "keywords": result.get("keywords", []),
        "is_processable": result.get("is_processable", True),
        "reason": result.get("reason", ""),
    }


# ── 작성 Agent ──────────────────────────────────────────────────
_WRITE_SYSTEM = """당신은 대한민국 정부 부처 민원 답변 담당자입니다.
아래 원칙에 따라 공식 답변 초안을 작성하세요.

작성 원칙:
1. 격식체(~합니다, ~입니다) 사용
2. 법령 근거를 반드시 인용 (예: "공무원 여비규정 제5조에 따르면")
3. 민원인의 핵심 질문에 직접 답변
4. 200~400자 분량
5. 인사말 → 핵심 답변(근거 인용) → 추가 안내 → 마무리 인사 순서

피드백이 있으면 반드시 반영하여 수정하세요."""


def write_draft(
    client: OpenAI,
    model: str,
    minwon_title: str,
    minwon_content: str,
    department: str,
    category: str,
    laws_context: str,
    past_context: str,
    feedback: str | None = None,
) -> dict:
    feedback_section = f"\n\n[검수 피드백 — 반드시 반영]\n{feedback}" if feedback else ""

    user_msg = (
        f"[민원 정보]\n제목: {minwon_title}\n본문: {minwon_content[:800]}\n"
        f"담당 부처: {department} | 유형: {category}\n\n"
        f"[참고 법령]\n{laws_context or '해당 없음'}\n\n"
        f"[과거 유사 답변]\n{past_context or '해당 없음'}"
        f"{feedback_section}"
    )

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": _WRITE_SYSTEM},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.3,
    )
    draft = response.choices[0].message.content
    return {"draft": draft, "length": len(draft)}


# ── 검수 Agent ──────────────────────────────────────────────────
_REVIEW_SYSTEM = """당신은 정부 민원 답변 품질 검수 담당자입니다.
답변 초안을 검토하고 아래 JSON을 반환하세요. 다른 텍스트 없이 JSON만 출력합니다.

{
  "approved": true 또는 false,
  "tone_ok": true/false,
  "accuracy_ok": true/false,
  "evidence_ok": true/false,
  "completeness_ok": true/false,
  "review_comments": "한 줄 검수 의견",
  "feedback": "approved=false일 때 구체적 수정 지시 (무엇을 어떻게 고쳐야 하는지)"
}

approved=true 조건: 격식체 사용, 법령 인용 있음, 핵심 질문 답변됨, 명백한 오류 없음
approved=false: 위 중 하나라도 심각하게 미달할 때"""


def review_draft(
    client: OpenAI,
    model: str,
    draft: str,
    minwon_title: str,
    minwon_content: str,
) -> dict:
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": _REVIEW_SYSTEM},
            {
                "role": "user",
                "content": (
                    f"[원본 민원]\n제목: {minwon_title}\n본문: {minwon_content[:400]}\n\n"
                    f"[검수할 답변 초안]\n{draft}"
                ),
            },
        ],
        response_format={"type": "json_object"},
        temperature=0.1,
    )
    result = json.loads(response.choices[0].message.content)
    return {
        "approved": result.get("approved", False),
        "tone_ok": result.get("tone_ok", False),
        "accuracy_ok": result.get("accuracy_ok", False),
        "evidence_ok": result.get("evidence_ok", False),
        "completeness_ok": result.get("completeness_ok", False),
        "review_comments": result.get("review_comments", ""),
        "feedback": result.get("feedback", ""),
    }
