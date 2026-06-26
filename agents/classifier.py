"""
[Agent 1: 분류]
민원 원문을 받아 담당 부처, 유형, 복잡도, 키워드를 분류합니다.
"""
import json
from openai import OpenAI
from utils.models import MinwonInput, ClassificationResult


SYSTEM_PROMPT = """당신은 대한민국 정부 민원 분류 전문가입니다.
주어진 민원을 분석하여 다음 항목을 JSON으로 반환하세요.

분류 기준:
- department (담당 부처): "인사혁신처", "행정안전부", "고용노동부", "국방부", "기타"
- category (민원 유형): "수당/여비", "임용/인사", "시험/자격", "휴직/병가", "민원/건의", "시스템/행정", "기타"
- complexity (복잡도): "단순" (법령 한 두 개로 해결) 또는 "복잡" (다수 법령, 사실관계 확인 필요)
- keywords: 검색에 활용할 핵심 키워드 최대 5개 (배열)
- is_processable: 처리 가능 여부 (정치적 의견, 단순 불만 등은 false)
- reason: is_processable=false인 경우 그 이유

JSON 형식으로만 응답하세요. 다른 텍스트 없이 JSON만 출력합니다."""


def classify(client: OpenAI, model: str, minwon: MinwonInput) -> ClassificationResult:
    user_message = f"""민원번호: {minwon.id}
제목: {minwon.title}
본문: {minwon.content[:1000]}"""

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
        response_format={"type": "json_object"},
        temperature=0.1,
    )

    result = json.loads(response.choices[0].message.content)

    return ClassificationResult(
        minwon=minwon,
        department=result.get("department", "기타"),
        category=result.get("category", "기타"),
        complexity=result.get("complexity", "단순"),
        keywords=result.get("keywords", []),
        is_processable=result.get("is_processable", True),
    )
