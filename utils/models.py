"""
에이전트 간 핸드오프 데이터 모델
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class MinwonInput:
    """엑셀에서 읽어온 민원 원본"""
    id: str
    title: str
    content: str


@dataclass
class ClassificationResult:
    """[분류 Agent] 출력 → [검색 Agent] 입력"""
    minwon: MinwonInput
    department: str          # 담당 부처 (예: 인사혁신처, 행정안전부)
    category: str            # 민원 유형 (예: 수당/여비, 임용/인사, 시험/자격, 휴직/병가, 민원/건의)
    complexity: str          # 단순 / 복잡
    keywords: list[str]      # 핵심 키워드
    is_processable: bool     # False면 정치적 민원 등 처리 불가


@dataclass
class SearchResult:
    """[검색 Agent] 출력 → [작성 Agent] 입력"""
    classification: ClassificationResult
    relevant_laws: list[dict]        # [{title, article, content}]
    past_responses: list[dict]       # [{id, title, summary}]
    search_summary: str              # 검색 결과 요약


@dataclass
class DraftResult:
    """[작성 Agent] 출력 → [검수 Agent] 입력"""
    search_result: SearchResult
    draft: str                       # 답변 초안 (근거 인용 포함)


@dataclass
class ReviewResult:
    """[검수 Agent] 최종 출력"""
    draft_result: DraftResult
    approved: bool
    final_draft: Optional[str]       # approved=True일 때 최종본
    revision_notes: Optional[str]    # approved=False일 때 수정 지시
    review_comments: str             # 검수 의견 (말투/정확성/근거)
