"""
[Agent 3: 작성]
검색 결과를 바탕으로 공식 민원 답변 초안을 생성합니다.
"""
import json
from openai import OpenAI
from utils.models import SearchResult, DraftResult


SYSTEM_PROMPT = """당신은 대한민국 정부 부처의 민원 답변 담당자입니다.
다음 원칙에 따라 공식 답변 초안을 작성하세요:

작성 원칙:
1. 정중하고 격식체(~합니다, ~입니다) 사용
2. 법령 근거를 명확히 인용 (예: "공무원 여비규정 제5조에 따르면")
3. 민원인의 질문에 직접 답변 (핵심 먼저, 설명 후)
4. 추가 문의처 또는 안내 사항 포함
5. 200~400자 분량

답변 형식:
- 인사말
- 질문에 대한 직접 답변 (근거 인용)
- 추가 안내 사항
- 마무리 인사"""


def write(client: OpenAI, model: str, search_result: SearchResult) -> DraftResult:
    cl = search_result.classification
    minwon = cl.minwon

    context = f"""[민원 내용]
번호: {minwon.id}
제목: {minwon.title}
본문: {minwon.content[:800]}

[분류 정보]
부처: {cl.department} | 유형: {cl.category} | 복잡도: {cl.complexity}

[검색 요약]
{search_result.search_summary}

[참고 법령]
{json.dumps(search_result.relevant_laws, ensure_ascii=False, indent=2)}"""

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": context},
        ],
        temperature=0.3,
    )

    return DraftResult(
        search_result=search_result,
        draft=response.choices[0].message.content,
    )
