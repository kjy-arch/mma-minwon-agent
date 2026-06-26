"""
[Agent 2: 검색]
분류 결과를 받아 관련 법령과 과거 유사 답변을 찾아 요약합니다.
"""
import json
from openai import OpenAI
from utils.models import ClassificationResult, SearchResult


def _search_laws(laws_db: list[dict], keywords: list[str], category: str) -> list[dict]:
    """키워드 및 카테고리 기반 법령 검색 (간단한 키워드 매칭)"""
    scores: list[tuple[int, dict]] = []
    search_terms = set(keywords + [category])

    for law in laws_db:
        law_keywords = set(law.get("keywords", []))
        score = len(search_terms & law_keywords)
        if score > 0:
            scores.append((score, law))

    scores.sort(key=lambda x: x[0], reverse=True)
    return [law for _, law in scores[:3]]


def _search_past_responses(responses_db: list[dict], keywords: list[str], category: str) -> list[dict]:
    """과거 답변 검색"""
    results = []
    for resp in responses_db:
        if resp.get("category") == category:
            results.append(resp)
        elif any(kw in resp["title"] for kw in keywords):
            results.append(resp)
    return results[:2]


SYSTEM_PROMPT = """당신은 정부 민원 답변 지원 전문가입니다.
민원 내용과 검색된 법령/과거 답변을 바탕으로 답변 작성에 필요한 핵심 정보를 요약하세요.

요약 포함 사항:
1. 민원의 핵심 질문 (1-2문장)
2. 적용 가능한 법령 및 규정 요점
3. 과거 유사 사례 답변 핵심
4. 답변 시 주의사항

간결하고 정확하게 요약하세요 (300자 이내)."""


def search(
    client: OpenAI,
    model: str,
    classification: ClassificationResult,
    laws_db: list[dict],
    responses_db: list[dict],
) -> SearchResult:
    relevant_laws = _search_laws(laws_db, classification.keywords, classification.category)
    past_responses = _search_past_responses(responses_db, classification.keywords, classification.category)

    context = f"""민원 제목: {classification.minwon.title}
유형: {classification.category} | 부처: {classification.department}
키워드: {', '.join(classification.keywords)}

[관련 법령]
{json.dumps(relevant_laws, ensure_ascii=False, indent=2)}

[과거 유사 답변]
{json.dumps(past_responses, ensure_ascii=False, indent=2)}"""

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": context},
        ],
        temperature=0.1,
    )

    return SearchResult(
        classification=classification,
        relevant_laws=relevant_laws,
        past_responses=past_responses,
        search_summary=response.choices[0].message.content,
    )
