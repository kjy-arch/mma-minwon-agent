"""
results.json → 브라우저에서 볼 수 있는 HTML 리포트 생성
"""
import json
from pathlib import Path

BASE_DIR = Path(__file__).parent


def generate_html(results: list[dict]) -> str:
    approved = [r for r in results if r.get("status") == "approved"]
    revision = [r for r in results if r.get("status") == "revision_needed"]
    skipped = [r for r in results if r.get("status") == "not_processable"]
    errors = [r for r in results if r.get("status") == "error"]

    def badge(status):
        colors = {
            "approved": ("#d1fae5", "#065f46", "✅ 승인"),
            "revision_needed": ("#fef3c7", "#92400e", "⚠ 수정필요"),
            "not_processable": ("#e5e7eb", "#374151", "⏭ 처리불가"),
            "error": ("#fee2e2", "#991b1b", "❌ 오류"),
        }
        bg, text, label = colors.get(status, ("#e5e7eb", "#374151", status))
        return f'<span style="background:{bg};color:{text};padding:2px 8px;border-radius:9999px;font-size:0.75rem;font-weight:600">{label}</span>'

    def category_badge(cat):
        colors = {
            "수당/여비": "#dbeafe",
            "임용/인사": "#ede9fe",
            "시험/자격": "#fce7f3",
            "휴직/병가": "#dcfce7",
            "민원/건의": "#fef9c3",
            "시스템/행정": "#ffedd5",
            "기타": "#f3f4f6",
        }
        bg = colors.get(cat, "#f3f4f6")
        return f'<span style="background:{bg};padding:2px 8px;border-radius:4px;font-size:0.75rem">{cat}</span>'

    cards = []
    for r in results:
        status = r.get("status", "error")
        final = r.get("final_draft") or r.get("draft", "")
        revision_notes = r.get("revision_notes") or ""
        review_comments = r.get("review_comments", "")
        keywords = r.get("keywords", [])
        complexity = r.get("complexity", "")

        final_html = final.replace("\n", "<br>") if final else ""
        revision_html = revision_notes.replace("\n", "<br>") if revision_notes else ""

        revision_section = ""
        if revision_notes:
            revision_section = f"""
            <div style="margin-top:12px;padding:10px;background:#fef3c7;border-radius:6px;border-left:3px solid #f59e0b">
              <div style="font-size:0.75rem;font-weight:600;color:#92400e;margin-bottom:4px">🔧 수정 지시</div>
              <div style="font-size:0.85rem;color:#78350f">{revision_html}</div>
            </div>"""

        keywords_html = " ".join(
            f'<span style="background:#f1f5f9;padding:2px 6px;border-radius:4px;font-size:0.7rem;color:#64748b">{k}</span>'
            for k in keywords
        )

        cards.append(f"""
        <div style="background:white;border:1px solid #e2e8f0;border-radius:10px;padding:20px;margin-bottom:16px;box-shadow:0 1px 3px rgba(0,0,0,0.05)">
          <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;margin-bottom:12px">
            <div style="flex:1">
              <div style="font-size:0.75rem;color:#94a3b8;margin-bottom:4px">{r.get('id','')}</div>
              <div style="font-weight:600;color:#1e293b;font-size:0.95rem">{r.get('title','')}</div>
            </div>
            <div style="display:flex;gap:6px;flex-shrink:0;align-items:center">
              {badge(status)}
            </div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px">
            {category_badge(r.get('category','기타'))}
            <span style="background:#f8fafc;border:1px solid #e2e8f0;padding:2px 8px;border-radius:4px;font-size:0.75rem;color:#64748b">{r.get('department','')}</span>
            <span style="background:#f8fafc;border:1px solid #e2e8f0;padding:2px 8px;border-radius:4px;font-size:0.75rem;color:#64748b">{complexity}</span>
          </div>
          {f'<div style="margin-bottom:8px">{keywords_html}</div>' if keywords_html else ''}
          {"" if not final_html else f'''
          <details style="margin-top:8px">
            <summary style="cursor:pointer;color:#3b82f6;font-size:0.85rem;font-weight:500;padding:6px 0">📄 최종 답변 보기</summary>
            <div style="margin-top:8px;padding:12px;background:#f8fafc;border-radius:6px;font-size:0.85rem;line-height:1.7;color:#334155;border:1px solid #e2e8f0">{final_html}</div>
          </details>'''}
          {f'<div style="margin-top:8px;padding:8px 10px;background:#f0fdf4;border-radius:6px;font-size:0.8rem;color:#166534"><b>검수 의견:</b> {review_comments}</div>' if review_comments else ''}
          {revision_section}
        </div>""")

    cards_html = "\n".join(cards)

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>민원 처리 결과 리포트</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f8fafc; color: #334155; }}
  .container {{ max-width: 900px; margin: 0 auto; padding: 24px 16px; }}
  .header {{ background: linear-gradient(135deg, #1e40af, #7c3aed); color: white; border-radius: 12px; padding: 24px; margin-bottom: 24px; }}
  .header h1 {{ font-size: 1.5rem; margin-bottom: 6px; }}
  .header p {{ opacity: 0.85; font-size: 0.9rem; }}
  .stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 24px; }}
  .stat {{ background: white; border-radius: 8px; padding: 16px; text-align: center; border: 1px solid #e2e8f0; }}
  .stat .num {{ font-size: 2rem; font-weight: 700; }}
  .stat .label {{ font-size: 0.75rem; color: #64748b; margin-top: 2px; }}
  .filter-bar {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }}
  .filter-btn {{ padding: 6px 14px; border: 1px solid #e2e8f0; border-radius: 999px; background: white; cursor: pointer; font-size: 0.8rem; transition: all 0.15s; }}
  .filter-btn:hover, .filter-btn.active {{ background: #1e40af; color: white; border-color: #1e40af; }}
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <h1>📋 민원 초안 생성 Multi-Agent 결과</h1>
    <p>Gemini 2.5 Flash · 분류 → 검색 → 작성 → 검수 파이프라인 · 총 {len(results)}건 처리</p>
  </div>

  <div class="stats">
    <div class="stat">
      <div class="num" style="color:#1e40af">{len(results)}</div>
      <div class="label">전체</div>
    </div>
    <div class="stat">
      <div class="num" style="color:#059669">{len(approved)}</div>
      <div class="label">✅ 승인</div>
    </div>
    <div class="stat">
      <div class="num" style="color:#d97706">{len(revision)}</div>
      <div class="label">⚠ 수정필요</div>
    </div>
    <div class="stat">
      <div class="num" style="color:#6b7280">{len(skipped) + len(errors)}</div>
      <div class="label">⏭ 기타</div>
    </div>
  </div>

  <div id="cards">
    {cards_html}
  </div>
</div>
</body>
</html>"""


def main():
    results_path = BASE_DIR / "results.json"
    if not results_path.exists():
        print("results.json 파일이 없습니다. 먼저 main.py를 실행하세요.")
        return

    with open(results_path, encoding="utf-8") as f:
        results = json.load(f)

    html = generate_html(results)
    out = BASE_DIR / "report.html"
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"리포트 생성 완료: {out}")


if __name__ == "__main__":
    main()
