"""
민원 초안 생성 Multi-Agent — 오케스트레이터 버전

실행:
  python main.py                    # 전체 민원 처리
  python main.py --id 000002       # 특정 민원만
  python main.py --limit 3         # 처음 N개만
"""
import json
import os
import sys
import argparse
from pathlib import Path

if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
from openai import OpenAI

from utils.excel_reader import load_minwon_data
from agents.orchestrator import run as orchestrator_run
from utils.pixel_reporter import get_reporter

load_dotenv()
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"

TOOL_ICONS = {
    "classify_minwon": "🏷",
    "search_laws": "📚",
    "search_past_responses": "🗂",
    "write_draft": "✍",
    "review_draft": "🔍",
    "finish": "✅",
}


def load_db():
    with open(DATA_DIR / "mock_laws.json", encoding="utf-8") as f:
        laws = json.load(f)
    with open(DATA_DIR / "mock_past_responses.json", encoding="utf-8") as f:
        responses = json.load(f)
    return laws, responses


def step_printer(step: dict):
    """오케스트레이터 tool_call 실시간 출력"""
    icon = TOOL_ICONS.get(step["tool"], "⚙")
    name = step["tool"]
    result = step["result"]

    if name == "classify_minwon":
        print(f"  {icon} classify → {result.get('department')} | {result.get('category')} | {result.get('complexity')}")
        if not result.get("is_processable"):
            print(f"     ⚠  처리 불가: {result.get('reason', '')}")
    elif name == "search_laws":
        print(f"  {icon} search_laws({step['args'].get('keywords')}) → {result.get('count', 0)}건")
    elif name == "search_past_responses":
        print(f"  {icon} search_past({step['args'].get('category')}) → {result.get('count', 0)}건")
    elif name == "write_draft":
        retry = " [재작성]" if step["args"].get("feedback") else ""
        print(f"  {icon} write_draft{retry} → {result.get('length', 0)}자")
    elif name == "review_draft":
        approved = result.get("approved", False)
        print(f"  {icon} review_draft → {'승인' if approved else '반려'}: {result.get('review_comments', '')[:60]}")
    elif name == "finish":
        print(f"  {icon} finish({result.get('status')})")


def process_one(client, model, minwon, laws_db, responses_db) -> dict:
    print(f"\n{'='*60}")
    print(f"[민원] {minwon.id}: {minwon.title}")
    print(f"{'='*60}")
    print("  오케스트레이터 실행 중...")

    reporter = get_reporter()
    session_id = f"mma-{minwon.id}"
    reporter.session_start(session_id)

    result = orchestrator_run(
        client=client,
        model=model,
        minwon_id=minwon.id,
        minwon_title=minwon.title,
        minwon_content=minwon.content,
        laws_db=laws_db,
        responses_db=responses_db,
        step_callback=step_printer,
        pixel_reporter=reporter,
        pixel_session_id=session_id,
    )

    reporter.turn_end(session_id)
    reporter.session_end(session_id)

    status = result.get("status", "error")
    total_steps = len(result.get("steps", []))
    print(f"\n  → 완료: {status} ({total_steps}번의 tool 호출)")

    if result.get("final_draft"):
        print(f"\n[최종 답변]")
        print("-" * 40)
        print(result["final_draft"])

    return result


def main():
    parser = argparse.ArgumentParser(description="민원 초안 생성 Multi-Agent (오케스트레이터)")
    parser.add_argument("--id", help="특정 민원 ID (예: 000002)")
    parser.add_argument("--limit", type=int, help="처리할 민원 수")
    parser.add_argument("--output", default="results.json")
    args = parser.parse_args()

    api_key = os.getenv("OPENROUTER_API_KEY")
    base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    model = os.getenv("MODEL_NAME", "google/gemini-2.5-flash")

    if not api_key:
        print("OPENROUTER_API_KEY 없음. .env 확인")
        sys.exit(1)

    client = OpenAI(api_key=api_key, base_url=base_url)
    print(f"모델: {model} | 아키텍처: 오케스트레이터 멀티에이전트")

    minwon_list = load_minwon_data(DATA_DIR / "minwon_data.xlsx")
    laws_db, responses_db = load_db()

    if args.id:
        minwon_list = [m for m in minwon_list if args.id in m.id]
    if args.limit:
        minwon_list = minwon_list[: args.limit]

    print(f"처리할 민원: {len(minwon_list)}건\n")

    results = []
    for minwon in minwon_list:
        try:
            r = process_one(client, model, minwon, laws_db, responses_db)
            # messages는 크기가 크므로 저장 제외
            r.pop("messages", None)
            results.append(r)
        except Exception as e:
            print(f"오류 [{minwon.id}]: {e}")
            results.append({"id": minwon.id, "title": minwon.title, "status": "error", "error": str(e)})

    out = BASE_DIR / args.output
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    approved = sum(1 for r in results if r.get("status") == "approved")
    revision = sum(1 for r in results if r.get("status") == "revision_needed")
    skipped = sum(1 for r in results if r.get("status") == "not_processable")
    errors = sum(1 for r in results if r.get("status") == "error")

    print(f"\n{'='*60}")
    print(f"완료: {len(results)}건 | 승인 {approved} | 수정필요 {revision} | 불가 {skipped} | 오류 {errors}")
    print(f"결과: {out}")


if __name__ == "__main__":
    main()
