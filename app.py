"""
민원 초안 생성 Multi-Agent — Streamlit UI (오케스트레이터 버전)
실행: streamlit run app.py
"""
import html
import json
import os
import sys
import tempfile
from pathlib import Path

import streamlit as st
import openpyxl
from dotenv import load_dotenv
from openai import OpenAI

sys.path.insert(0, str(Path(__file__).parent))

from utils.models import MinwonInput
from agents.orchestrator import run as orchestrator_run

load_dotenv()
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"

# ── 페이지 설정 ──────────────────────────────────────────────────
st.set_page_config(
    page_title="민원 Multi-Agent",
    page_icon="📋",
    layout="wide",
)
st.markdown("""
<style>
.block-container { padding-top: 0.5rem; }
div[data-testid="metric-container"] {
    background: #f8fafc; border: 1px solid #e2e8f0;
    border-radius: 8px; padding: 10px;
}
.step-row { padding: 6px 10px; border-radius: 6px; margin-bottom: 4px; font-size: 0.85rem; }

/* 탭을 더 크고 명확하게 */
button[data-baseweb="tab"] {
    font-size: 1rem !important;
    font-weight: 600 !important;
    padding: 10px 20px !important;
}
div[data-baseweb="tab-list"] {
    gap: 8px;
    border-bottom: 2px solid #e2e8f0;
    margin-bottom: 16px;
}
</style>
""", unsafe_allow_html=True)

TOOL_ICONS = {
    "classify_minwon":      ("🏷", "#dbeafe"),
    "search_laws":          ("📚", "#ede9fe"),
    "search_past_responses":("🗂", "#fce7f3"),
    "write_draft":          ("✍️", "#dcfce7"),
    "review_draft":         ("🔍", "#fef9c3"),
    "finish":               ("✅", "#f0fdf4"),
}

# ── 상태 초기화 ──────────────────────────────────────────────────
for k, v in [("results", []), ("minwon_list", []), ("api_key", "")]:
    if k not in st.session_state:
        st.session_state[k] = v


@st.cache_data
def load_db():
    with open(DATA_DIR / "mock_laws.json", encoding="utf-8") as f:
        laws = json.load(f)
    with open(DATA_DIR / "mock_past_responses.json", encoding="utf-8") as f:
        resp = json.load(f)
    return laws, resp


def load_excel(path) -> list[MinwonInput]:
    wb = openpyxl.load_workbook(path)
    ws = wb.active
    out = []
    for row in list(ws.iter_rows(values_only=True))[1:]:
        if row[0]:
            out.append(MinwonInput(
                str(row[0]),
                html.unescape(str(row[1] or "")),
                html.unescape(str(row[2] or "")),
            ))
    return out


def status_badge(s):
    m = {"approved": "🟢 승인", "revision_needed": "🟡 수정필요",
         "not_processable": "⚪ 처리불가", "error": "🔴 오류"}
    return m.get(s, s)


def render_step(step: dict) -> str:
    """단일 step을 사람이 읽기 좋게 포맷"""
    name = step["tool"]
    args = step["args"]
    res  = step["result"]
    icon, _ = TOOL_ICONS.get(name, ("⚙", "#f3f4f6"))

    if name == "classify_minwon":
        proc = "✅ 처리가능" if res.get("is_processable") else "⛔ 처리불가"
        return f"{icon} **분류** → {res.get('department')} | {res.get('category')} | {res.get('complexity')} | {proc}"
    if name == "search_laws":
        kws = ", ".join(args.get("keywords", []))
        return f"{icon} **법령 검색** `{kws}` → {res.get('count', 0)}건 발견"
    if name == "search_past_responses":
        return f"{icon} **과거 답변 검색** `{args.get('category', '')}` → {res.get('count', 0)}건 발견"
    if name == "write_draft":
        retry = " (재작성)" if args.get("feedback") else ""
        return f"{icon} **초안 작성**{retry} → {res.get('length', 0)}자"
    if name == "review_draft":
        ok = "✅ 승인" if res.get("approved") else "❌ 반려"
        return f"{icon} **검수** → {ok} · {res.get('review_comments', '')[:60]}"
    if name == "finish":
        return f"{icon} **종료** → {res.get('status')}"
    return f"⚙ {name}"


# ── 사이드바 ─────────────────────────────────────────────────────
with st.sidebar:
    st.title("⚙️ 설정")
    api_key = st.text_input(
        "OpenRouter API Key", type="password",
        value=os.getenv("OPENROUTER_API_KEY", ""),
    )
    if api_key:
        st.session_state.api_key = api_key

    model = st.selectbox(
        "모델",
        ["google/gemini-2.5-flash", "google/gemini-2.0-flash-001", "openai/gpt-4o-mini"],
    )

    st.divider()
    st.markdown("**아키텍처: 오케스트레이터 멀티에이전트**")
    st.markdown("""
```
Orchestrator LLM
 ├─ classify_minwon()   → 분류 Agent
 ├─ search_laws()       → DB 검색
 ├─ search_past()       → DB 검색
 ├─ write_draft()       → 작성 Agent
 ├─ review_draft()      → 검수 Agent
 └─ finish()            → 종료
```
오케스트레이터가 흐름·횟수·루프백을 자율 결정합니다.
""")

    st.divider()
    if st.session_state.results:
        r = st.session_state.results
        cols = st.columns(2)
        cols[0].metric("총 처리", len(r))
        cols[1].metric("승인", sum(1 for x in r if x.get("status") == "approved"))
        cols[0].metric("수정필요", sum(1 for x in r if x.get("status") == "revision_needed"))
        cols[1].metric("처리불가", sum(1 for x in r if x.get("status") == "not_processable"))

        st.download_button(
            "📥 결과 JSON 다운로드",
            data=json.dumps(r, ensure_ascii=False, indent=2),
            file_name="results.json",
            mime="application/json",
            use_container_width=True,
        )


# ── 헤더 + 탭 ───────────────────────────────────────────────────
st.title("📋 민원 초안 생성 Multi-Agent")
st.markdown(
    "아래 탭을 클릭해 이동하세요 &nbsp;|&nbsp; "
    "**① 실행** — 데이터 로드 및 파이프라인 구동 &nbsp;|&nbsp; "
    "**② 결과 목록** — 처리된 민원 전체 보기 &nbsp;|&nbsp; "
    "**③ 상세 보기** — 오케스트레이터 의사결정 추적"
)
st.divider()

tab_run, tab_list, tab_detail = st.tabs(["🚀  실행", "📊  결과 목록", "🔍  상세 보기"])


# ═══════════════════════════════════════════════════════
# 탭 1: 실행
# ═══════════════════════════════════════════════════════
with tab_run:
    st.subheader("데이터 로드")
    col1, col2 = st.columns([1, 1], gap="large")

    with col1:
        uploaded = st.file_uploader("엑셀 파일 (.xlsx)", type=["xlsx"])
        default_path = DATA_DIR / "minwon_data.xlsx"

        if not uploaded and default_path.exists():
            if st.button("기본 데이터 로드 (40건)", use_container_width=True):
                st.session_state.minwon_list = load_excel(str(default_path))
                st.success(f"✅ {len(st.session_state.minwon_list)}건 로드")

        if uploaded:
            with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
                tmp.write(uploaded.read())
                tmp_path = tmp.name
            st.session_state.minwon_list = load_excel(tmp_path)
            st.success(f"✅ {len(st.session_state.minwon_list)}건 로드")

    with col2:
        n = len(st.session_state.minwon_list)
        max_n = max(n, 2)
        limit = st.slider("처리할 민원 수", 1, max_n, min(5, max_n))

    if st.session_state.minwon_list:
        st.divider()
        st.caption(f"미리보기 (상위 8건)")
        st.dataframe(
            [{"번호": m.id, "제목": m.title[:45] + "..." if len(m.title) > 45 else m.title}
             for m in st.session_state.minwon_list[:8]],
            hide_index=True, use_container_width=True,
        )

    st.divider()
    can_run = bool(st.session_state.minwon_list) and bool(st.session_state.api_key)
    if not st.session_state.api_key:
        st.warning("사이드바에서 API 키를 입력하세요")

    if st.button("🚀 오케스트레이터 실행", disabled=not can_run,
                 use_container_width=True, type="primary"):

        client = OpenAI(
            api_key=st.session_state.api_key,
            base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
        )
        laws_db, responses_db = load_db()
        target = st.session_state.minwon_list[:limit]
        st.session_state.results = []

        progress = st.progress(0)
        status_txt = st.empty()

        for i, minwon in enumerate(target):
            status_txt.markdown(f"**[{i+1}/{len(target)}]** `{minwon.id}` — {minwon.title[:40]}")

            # 실시간 step 표시 컨테이너
            step_container = st.container()
            step_log = step_container.empty()
            live_steps: list[str] = []

            def on_step(step, _log=step_log, _steps=live_steps):
                _steps.append(render_step(step))
                _log.markdown("\n\n".join(f"> {s}" for s in _steps[-6:]))

            try:
                result = orchestrator_run(
                    client=client, model=model,
                    minwon_id=minwon.id,
                    minwon_title=minwon.title,
                    minwon_content=minwon.content,
                    laws_db=laws_db, responses_db=responses_db,
                    step_callback=on_step,
                )
                # messages 제거 (크기)
                result.pop("messages", None)
                st.session_state.results.append(result)
            except Exception as e:
                st.session_state.results.append({
                    "id": minwon.id, "title": minwon.title,
                    "status": "error", "error": str(e), "steps": [],
                })

            progress.progress((i + 1) / len(target))

        status_txt.success(f"✅ {len(target)}건 완료! '결과 목록' 탭을 확인하세요.")

        # 저장
        with open(BASE_DIR / "results.json", "w", encoding="utf-8") as f:
            json.dump(st.session_state.results, f, ensure_ascii=False, indent=2)


# ═══════════════════════════════════════════════════════
# 탭 2: 결과 목록
# ═══════════════════════════════════════════════════════
with tab_list:
    if not st.session_state.results:
        st.info("아직 결과가 없습니다. '실행' 탭에서 파이프라인을 실행하세요.")
    else:
        results = st.session_state.results

        # 필터
        fc1, fc2, fc3 = st.columns(3)
        with fc1:
            f_status = st.multiselect(
                "상태",
                ["approved", "revision_needed", "not_processable", "error"],
                default=["approved", "revision_needed", "not_processable", "error"],
                format_func=status_badge,
            )
        with fc2:
            all_cats = sorted(set(r.get("category", "기타") for r in results))
            f_cat = st.multiselect("유형", all_cats, default=all_cats)
        with fc3:
            q = st.text_input("제목 검색")

        filtered = [
            r for r in results
            if r.get("status") in f_status
            and r.get("category", "기타") in f_cat
            and (not q or q.lower() in r.get("title", "").lower())
        ]
        st.caption(f"{len(filtered)}건")

        for r in filtered:
            steps = r.get("steps", [])
            tool_seq = " → ".join(TOOL_ICONS.get(s["tool"], ("⚙",""))[0] for s in steps)

            with st.expander(
                f"{status_badge(r.get('status','error'))}  `{r['id']}`  {r.get('title','')[:50]}",
                expanded=False,
            ):
                mc1, mc2, mc3 = st.columns(3)
                mc1.metric("유형", r.get("category", "-"))
                mc2.metric("부처", r.get("department", "-"))
                mc3.metric("Tool 호출", f"{len(steps)}회")

                if tool_seq:
                    st.markdown(f"**호출 순서:** {tool_seq}")

                if r.get("final_draft"):
                    st.markdown("**최종 답변**")
                    st.info(r["final_draft"])

                if r.get("reason"):
                    st.warning(f"사유: {r['reason']}")

                if st.button("상세 보기", key=f"sel_{r['id']}"):
                    st.session_state.selected_id = r["id"]
                    st.rerun()


# ═══════════════════════════════════════════════════════
# 탭 3: 상세 보기 — 오케스트레이터 의사결정 추적
# ═══════════════════════════════════════════════════════
with tab_detail:
    sel_id = st.session_state.get("selected_id")

    if not sel_id or not st.session_state.results:
        st.info("'결과 목록' 탭에서 민원을 선택하면 오케스트레이터의 전체 의사결정 과정이 여기 표시됩니다.")
    else:
        r = next((x for x in st.session_state.results if x["id"] == sel_id), None)
        if not r:
            st.warning("선택된 민원을 찾을 수 없습니다.")
        else:
            st.subheader(r.get("title", ""))
            st.caption(f"민원번호: {r['id']} | 최종 상태: {status_badge(r.get('status',''))}")

            left, right = st.columns([1, 1], gap="large")

            with left:
                # ── 원본 민원 ────────────────────────────
                with st.expander("📩 원본 민원", expanded=True):
                    st.write(r.get("content") or r.get("title", ""))

                # ── 오케스트레이터 의사결정 타임라인 ──────
                st.markdown("#### 🤖 오케스트레이터 의사결정 과정")
                steps = r.get("steps", [])
                for idx, step in enumerate(steps):
                    name = step["tool"]
                    icon, bg = TOOL_ICONS.get(name, ("⚙", "#f3f4f6"))
                    label = render_step(step)

                    st.markdown(
                        f"<div class='step-row' style='background:{bg}'>"
                        f"<b>Step {idx+1}</b> &nbsp; {label}</div>",
                        unsafe_allow_html=True,
                    )

                    # 검수 반려면 피드백 표시
                    if name == "review_draft" and not step["result"].get("approved"):
                        st.markdown(
                            f"<div style='margin-left:20px;padding:6px 10px;"
                            f"background:#fee2e2;border-radius:6px;font-size:0.8rem;"
                            f"color:#991b1b'>💬 {step['result'].get('feedback','')}</div>",
                            unsafe_allow_html=True,
                        )

            with right:
                # ── 단계별 상세 결과 ─────────────────────
                st.markdown("#### 📋 단계별 상세 결과")

                for step in steps:
                    name = step["tool"]
                    icon, _ = TOOL_ICONS.get(name, ("⚙", ""))
                    res = step["result"]

                    if name == "classify_minwon":
                        with st.expander(f"{icon} 분류 결과"):
                            st.json({k: v for k, v in res.items() if k != "reason"})

                    elif name == "search_laws" and res.get("laws"):
                        with st.expander(f"{icon} 검색된 법령 ({res['count']}건)"):
                            for law in res["laws"]:
                                st.markdown(f"**{law['title']} {law['article']}**")
                                st.caption(law["content"][:150])

                    elif name == "search_past_responses" and res.get("responses"):
                        with st.expander(f"{icon} 과거 답변 ({res['count']}건)"):
                            for pr in res["responses"]:
                                st.markdown(f"**{pr['title']}**")
                                st.caption(pr["summary"][:120])

                    elif name == "write_draft":
                        label = "✍️ 초안 (재작성)" if step["args"].get("feedback") else "✍️ 초안"
                        with st.expander(label):
                            st.write(res.get("draft", ""))

                    elif name == "review_draft":
                        with st.expander(f"{icon} 검수 결과"):
                            checks = {
                                "말투": res.get("tone_ok"),
                                "정확성": res.get("accuracy_ok"),
                                "근거": res.get("evidence_ok"),
                                "완결성": res.get("completeness_ok"),
                            }
                            cols = st.columns(4)
                            for col, (k, v) in zip(cols, checks.items()):
                                col.metric(k, "✅" if v else "❌")
                            st.caption(res.get("review_comments", ""))
                            if res.get("feedback"):
                                st.warning(res["feedback"])

                # ── 최종 답변 ─────────────────────────────
                if r.get("final_draft"):
                    st.divider()
                    st.markdown("#### ✅ 최종 답변")
                    st.success(r["final_draft"])

                if r.get("reason"):
                    st.warning(f"처리 사유: {r['reason']}")
