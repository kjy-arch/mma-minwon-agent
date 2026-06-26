"""
민원 AI 처리 웹앱 — 픽셀 오피스(좌) + 민원 입력(우) 분할 화면

실행:
  python mma_server.py

브라우저:
  http://127.0.0.1:3200

pixel-agents 서버(http://127.0.0.1:3100)가 먼저 실행 중이어야 합니다.
"""
import json
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
from openai import OpenAI

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))

from agents.orchestrator import run as orchestrator_run
from utils.pixel_reporter import get_reporter

load_dotenv()

PORT = 3200
_api_key = os.getenv("OPENROUTER_API_KEY", "")
_base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
_model = os.getenv("MODEL_NAME", "google/gemini-2.5-flash")

client = OpenAI(api_key=_api_key, base_url=_base_url)

# ── 전문 에이전트 세션 (영구 캐릭터) ─────────────────────────────────

# 각 담당자의 고정 session_id와 표시 이름
ORCHESTRATOR_SID = "mma-orchestrator"
ORCHESTRATOR_NAME = "오케스트레이터"

SPECIALISTS: dict[str, tuple[str, str]] = {
    # tool_name: (session_id, 한국어 이름)
    "classify_minwon":       ("mma-classify",  "민원-분류"),
    "search_laws":           ("mma-laws",       "법령-검색"),
    "search_past_responses": ("mma-past",       "사례-검색"),
    "write_draft":           ("mma-write",      "초안-작성"),
    "review_draft":          ("mma-review",     "초안-검수"),
}


def _make_cwd(name: str) -> str:
    """캐릭터 라벨용 가짜 cwd — path.basename()이 name을 반환하도록."""
    return str(BASE_DIR / name)


def _ensure_sessions() -> None:
    """모든 영구 세션을 등록. 이미 등록된 세션은 서버에서 무시(dedup)."""
    r = get_reporter()
    r.session_start(ORCHESTRATOR_SID, cwd=_make_cwd(ORCHESTRATOR_NAME))
    for _tool, (sid, name) in SPECIALISTS.items():
        r.session_start(sid, cwd=_make_cwd(name))


# ── RoutingReporter — 툴 이벤트를 전문 에이전트 세션으로 라우팅 ────────

class RoutingReporter:
    """
    orchestrator.py의 pixel_reporter 호출을 가로채서 각 툴의 담당 세션으로 라우팅.
    is_subagent 플래그를 항상 False로 보내므로 서브캐릭터 대신 전문가 캐릭터가 애니메이션.
    """

    def __init__(self, base):
        self._base = base

    def tool_start(self, session_id, tool_name, tool_id=None, args=None, is_subagent=False):
        if tool_name in SPECIALISTS:
            target_sid = SPECIALISTS[tool_name][0]
            return self._base.tool_start(target_sid, tool_name, tool_id=tool_id, args=args, is_subagent=False)
        return self._base.tool_start(session_id, tool_name, tool_id=tool_id, args=args, is_subagent=False)

    def tool_end(self, session_id, tool_id, tool_name="", is_subagent=False):
        if tool_name in SPECIALISTS:
            target_sid = SPECIALISTS[tool_name][0]
            self._base.tool_end(target_sid, tool_id, tool_name=tool_name, is_subagent=False)
        else:
            self._base.tool_end(session_id, tool_id, tool_name=tool_name, is_subagent=False)

    def turn_end(self, session_id):
        self._base.turn_end(session_id)

    def session_start(self, session_id, cwd=None):
        self._base.session_start(session_id, cwd=cwd)

    def session_end(self, session_id):
        self._base.session_end(session_id)


# ── 전역 잡 상태 ──────────────────────────────────────────────────

_job: dict = {"running": False, "result": None, "error": None}
_lock = threading.Lock()
_orch_tool_id: str | None = None


def _run_job(complaint_text: str) -> None:
    global _orch_tool_id
    reporter = get_reporter()
    routing = RoutingReporter(reporter)

    # 전문 에이전트 세션 등록 (미등록 시에만 생성)
    _ensure_sessions()
    time.sleep(0.3)  # 세션 등록 → 캐릭터 스폰 대기

    # 오케스트레이터 "총괄 중" 표시
    _orch_tool_id = reporter.tool_start(ORCHESTRATOR_SID, "orchestrating", is_subagent=False)

    try:
        result = orchestrator_run(
            client=client,
            model=_model,
            minwon_id=f"WEB-{uuid.uuid4().hex[:6]}",
            minwon_title="웹 민원",
            minwon_content=complaint_text,
            laws_db=laws_db,
            responses_db=responses_db,
            pixel_reporter=routing,        # ← RoutingReporter 사용
            pixel_session_id=ORCHESTRATOR_SID,
        )

        # 오케스트레이터 완료
        if _orch_tool_id:
            reporter.tool_end(ORCHESTRATOR_SID, _orch_tool_id, tool_name="orchestrating")
        reporter.turn_end(ORCHESTRATOR_SID)

        # session_end 미호출 → 모든 캐릭터가 화면에 잔류

        result.pop("messages", None)
        with _lock:
            _job["running"] = False
            _job["result"] = result
            _job["error"] = None

    except Exception as exc:
        if _orch_tool_id:
            reporter.tool_end(ORCHESTRATOR_SID, _orch_tool_id, tool_name="orchestrating")
        with _lock:
            _job["running"] = False
            _job["result"] = None
            _job["error"] = str(exc)


def _load_db():
    data_dir = BASE_DIR / "data"
    with open(data_dir / "mock_laws.json", encoding="utf-8") as f:
        laws = json.load(f)
    with open(data_dir / "mock_past_responses.json", encoding="utf-8") as f:
        responses = json.load(f)
    return laws, responses


laws_db, responses_db = _load_db()

# ── HTML ──────────────────────────────────────────────────────────

HTML = """<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <title>민원 AI 처리 시스템</title>
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

    body {
      font-family: 'Noto Sans KR', 'Malgun Gothic', sans-serif;
      background: #0a0a14;
      color: #d0d0f0;
      height: 100vh;
      display: flex;
      overflow: hidden;
    }

    /* ─ 왼쪽 픽셀 오피스 ─ */
    .office-pane {
      flex: 0 0 70%;
      height: 100vh;
      border-right: 2px solid #3a3a5c;
      background: #0d0d1e;
    }
    .office-pane iframe {
      width: 100%;
      height: 100%;
      border: none;
      display: block;
    }

    /* ─ 오른쪽 패널 ─ */
    .input-pane {
      flex: 1;
      display: flex;
      flex-direction: column;
      background: #1e1e2e;
      overflow: hidden;
    }

    .pane-header {
      background: #12122a;
      border-bottom: 2px solid #3a3a5c;
      padding: 10px 14px;
      display: flex;
      align-items: center;
      gap: 8px;
      flex-shrink: 0;
    }
    .pane-header h1 {
      font-size: 12px;
      font-weight: 700;
      color: #9090c0;
      letter-spacing: 0.08em;
      text-transform: uppercase;
    }

    .dot {
      width: 8px; height: 8px;
      background: #3a3a5c;
      flex-shrink: 0;
    }
    .dot.running { background: #f0a020; animation: blink 0.7s step-end infinite; }
    .dot.done    { background: #40c060; }
    .dot.error   { background: #e04040; }
    @keyframes blink { 50% { opacity: 0; } }

    .pane-body {
      flex: 1;
      display: flex;
      flex-direction: column;
      padding: 14px;
      gap: 10px;
      overflow-y: auto;
    }

    label {
      display: block;
      font-size: 10px;
      color: #7070a0;
      text-transform: uppercase;
      letter-spacing: 0.1em;
      margin-bottom: 5px;
    }

    textarea {
      width: 100%;
      min-height: 130px;
      background: #12122a;
      color: #d0d0f0;
      border: 2px solid #3a3a5c;
      padding: 9px 11px;
      font-size: 13px;
      font-family: inherit;
      resize: vertical;
      outline: none;
      line-height: 1.6;
      border-radius: 0;
    }
    textarea:focus { border-color: #5858b0; }
    textarea:disabled { opacity: 0.45; }

    .btn {
      width: 100%;
      padding: 10px;
      background: #3a3aaa;
      color: #d0d0ff;
      border: 2px solid #5a5acc;
      font-size: 13px;
      font-weight: 700;
      cursor: pointer;
      letter-spacing: 0.05em;
      box-shadow: 2px 2px 0 #05050f;
      border-radius: 0;
      transition: background 0.1s, transform 0.08s, box-shadow 0.08s;
    }
    .btn:hover:not(:disabled) { background: #4a4ab8; }
    .btn:active:not(:disabled) { transform: translate(2px,2px); box-shadow: none; }
    .btn:disabled { opacity: 0.38; cursor: not-allowed; }

    .status-bar {
      font-size: 12px;
      color: #7070a0;
      text-align: center;
      min-height: 18px;
    }
    .status-bar.running { color: #f0a020; }
    .status-bar.done    { color: #40c060; }
    .status-bar.error   { color: #e06060; }

    hr { border: none; border-top: 1px solid #2a2a44; }

    .examples { display: flex; flex-direction: column; gap: 5px; }
    .chip {
      background: #12122a;
      border: 1px solid #2e2e50;
      color: #7070a0;
      font-size: 11px;
      padding: 5px 8px;
      cursor: pointer;
      text-align: left;
      border-radius: 0;
      transition: border-color 0.1s, color 0.1s;
    }
    .chip:hover { border-color: #5858b0; color: #b0b0e0; }

    .result-box {
      display: none;
      background: #12122a;
      border: 2px solid #3a3a5c;
      padding: 10px 12px;
      font-size: 12px;
      line-height: 1.7;
      white-space: pre-wrap;
      word-break: break-all;
      color: #b8b8d8;
      min-height: 960px;
      overflow-y: auto;
    }
    .result-box.show { display: block; }
  </style>
</head>
<body>

<div class="office-pane">
  <iframe src="http://127.0.0.1:3100" allowfullscreen></iframe>
</div>

<div class="input-pane">
  <div class="pane-header">
    <div class="dot" id="dot"></div>
    <h1>민원 AI 처리</h1>
  </div>

  <div class="pane-body">

    <div>
      <label>민원 내용</label>
      <textarea id="complaint" rows="6"
        placeholder="처리할 민원 내용을 입력하세요.

예) 우리 동네 공원 놀이기구가 낡아서 위험합니다. 교체를 요청합니다."></textarea>
    </div>

    <button class="btn" id="submitBtn" onclick="submitComplaint()">▶ 민원 처리 시작</button>

    <div class="status-bar" id="statusBar">대기 중 — 픽셀 오피스에서 에이전트를 확인하세요</div>

    <hr>

    <div>
      <label>예시 민원 (클릭 → 입력)</label>
      <div class="examples" id="examples"></div>
    </div>

    <hr>

    <div class="result-box" id="resultBox"></div>

  </div>
</div>

<script>
const EXAMPLES = [
  "우리 동네 공원 놀이기구가 낡아서 위험합니다. 긴급 교체를 요청합니다.",
  "아파트 단지 내 불법 주차 차량이 많아 통행에 불편합니다. 단속 강화를 요청합니다.",
];

const examplesEl = document.getElementById('examples');
EXAMPLES.forEach(text => {
  const btn = document.createElement('button');
  btn.className = 'chip';
  btn.textContent = text.length > 38 ? text.slice(0, 38) + '…' : text;
  btn.title = text;
  btn.onclick = () => { document.getElementById('complaint').value = text; };
  examplesEl.appendChild(btn);
});

let pollTimer = null;

async function submitComplaint() {
  const text = document.getElementById('complaint').value.trim();
  if (!text) { alert('민원 내용을 입력해 주세요.'); return; }

  setUI('running', '⏳ 에이전트 처리 중 — 픽셀 오피스를 확인하세요');

  try {
    const res = await fetch('/api/submit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ complaint: text }),
    });
    const data = await res.json();

    if (!res.ok) {
      setUI('error', '❌ ' + (data.error || '오류 발생'));
      return;
    }

    clearInterval(pollTimer);
    pollTimer = setInterval(poll, 1500);
  } catch {
    setUI('error', '❌ 서버 연결 실패 (mma_server.py 실행 확인)');
  }
}

async function poll() {
  try {
    const data = await fetch('/api/status').then(r => r.json());
    if (data.running) return;
    clearInterval(pollTimer);

    if (data.error) {
      setUI('error', '❌ ' + data.error);
    } else if (data.result) {
      const labels = {
        approved: '✅ 승인 완료',
        revision_needed: '⚠ 수정 필요',
        not_processable: '⬛ 처리 불가',
        error: '❌ 처리 오류',
      };
      setUI('done', labels[data.result.status] || data.result.status);

      if (data.result.final_draft) {
        const box = document.getElementById('resultBox');
        box.textContent = data.result.final_draft;
        box.className = 'result-box show';
      }
    }
  } catch { /* ignore */ }
}

function setUI(state, msg) {
  document.getElementById('dot').className = 'dot ' + (state !== 'idle' ? state : '');
  const bar = document.getElementById('statusBar');
  bar.className = 'status-bar ' + state;
  bar.textContent = msg;

  const busy = state === 'running';
  document.getElementById('submitBtn').disabled = busy;
  document.getElementById('complaint').disabled = busy;

  if (state !== 'done') {
    document.getElementById('resultBox').className = 'result-box';
  }
}
</script>
</body>
</html>"""


# ── HTTP 핸들러 ────────────────────────────────────────────────────

class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _json(self, code: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/status":
            with _lock:
                self._json(200, dict(_job))
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path != "/api/submit":
            self.send_response(404)
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length))
        text = body.get("complaint", "").strip()

        if not text:
            self._json(400, {"error": "민원 내용이 비어 있습니다"})
            return

        with _lock:
            if _job["running"]:
                self._json(409, {"error": "이미 처리 중입니다. 잠시 후 다시 시도하세요."})
                return
            _job["running"] = True
            _job["result"] = None
            _job["error"] = None

        threading.Thread(target=_run_job, args=(text,), daemon=True).start()
        self._json(200, {"status": "started"})


# ── 진입점 ────────────────────────────────────────────────────────

def main():
    if not _api_key:
        print("OPENROUTER_API_KEY 없음. .env 파일을 확인하세요.")
        sys.exit(1)

    print(f"[MMA 웹앱] 시작: http://127.0.0.1:{PORT}")
    print(f"[MMA 웹앱] pixel-agents: http://127.0.0.1:3100")
    print(f"[MMA 웹앱] 모델: {_model}")
    print("[MMA 웹앱] 에이전트 세션 등록 중...")

    # 서버 시작 직후 영구 에이전트 세션 등록
    def _startup_sessions():
        time.sleep(1.5)  # pixel-agents WebSocket 안정화 대기
        _ensure_sessions()
        print("[MMA 웹앱] 에이전트 6명 등록 완료 — http://127.0.0.1:3200 열기")

    threading.Thread(target=_startup_sessions, daemon=True).start()

    server = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[MMA 웹앱] 종료")


if __name__ == "__main__":
    main()
