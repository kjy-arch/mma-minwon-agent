"""
[Agent 4: 검수]
작성된 답변 초안의 말투, 정확성, 근거를 점검합니다.
승인 또는 수정 요청을 반환합니다.
"""
import json
from openai import OpenAI
from utils.models import DraftResult, ReviewResult


SYSTEM_PROMPT = """당신은 정부 민원 답변 품질 검수 담당자입니다.
다음 체크리스트를 기준으로 답변 초안을 검토하고 JSON으로 결과를 반환하세요.

검수 항목:
1. 말투 (tone): 격식체 사용 여부, 정중함, 공공기관 어조
2. 정확성 (accuracy): 법령 인용 정확성, 잘못된 정보 여부
3. 근거 (evidence): 구체적인 법령/규정 인용 포함 여부
4. 완결성 (completeness): 민원 핵심 질문에 대한 답변 여부

JSON 반환 형식:
{
  "approved": true/false,
  "tone_ok": true/false,
  "accuracy_ok": true/false,
  "evidence_ok": true/false,
  "completeness_ok": true/false,
  "review_comments": "검수 의견 (간결하게)",
  "revision_notes": "수정 지시 사항 (approved=false일 때만)",
  "final_draft": "최종 수정본 (approved=false이고 수정이 간단할 때 직접 수정)"
}

approved=true 조건: 4개 항목 모두 OK이거나 경미한 문제만 있는 경우"""


def review(client: OpenAI, model: str, draft_result: DraftResult) -> ReviewResult:
    cl = draft_result.search_result.classification
    minwon = cl.minwon

    context = f"""[원본 민원]
제목: {minwon.title}
핵심 내용: {minwon.content[:400]}

[답변 초안]
{draft_result.draft}

[참고한 법령]
{json.dumps(draft_result.search_result.relevant_laws, ensure_ascii=False, indent=2)}"""

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": context},
        ],
        response_format={"type": "json_object"},
        temperature=0.1,
    )

    result = json.loads(response.choices[0].message.content)
    approved = result.get("approved", False)

    return ReviewResult(
        draft_result=draft_result,
        approved=approved,
        final_draft=result.get("final_draft") or (draft_result.draft if approved else None),
        revision_notes=result.get("revision_notes"),
        review_comments=result.get("review_comments", ""),
    )
