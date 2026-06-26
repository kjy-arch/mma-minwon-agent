"""
Pixel Agents 리포터 — mma-minwon-agent → pixel-agents 서버로 이벤트 전송

pixel-agents standalone 서버(npx pixel-agents)가 먼저 실행 중이어야 합니다.
서버 정보는 ~/.pixel-agents/server.json에서 자동으로 읽습니다.
"""
import json
import os
import uuid
from pathlib import Path

try:
    import requests
    _HAS_REQUESTS = True
except ImportError:
    _HAS_REQUESTS = False


class PixelReporter:
    """
    pixel-agents 서버로 에이전트 이벤트를 HTTP POST로 전송합니다.
    연결 실패 시 조용히 무시하므로, 리포터가 없어도 에이전트는 정상 동작합니다.
    """

    def __init__(self):
        self._port: int | None = None
        self._token: str | None = None
        self._enabled = _HAS_REQUESTS
        if not _HAS_REQUESTS:
            print("[PixelReporter] 'requests' 패키지 없음 — pip install requests")
            return
        self._load_server_config()

    def _load_server_config(self) -> None:
        server_json = Path.home() / ".pixel-agents" / "server.json"
        if not server_json.exists():
            self._enabled = False
            self._port = None
            self._token = None
            return
        try:
            data = json.loads(server_json.read_text(encoding="utf-8"))
            self._port = data["port"]
            self._token = data.get("authToken") or data.get("token")
            self._enabled = True
        except Exception:
            self._enabled = False
            self._port = None
            self._token = None

    def _post(self, event: dict) -> None:
        if not _HAS_REQUESTS:
            return
        # Re-read server.json every call so restarts with new tokens are handled
        self._load_server_config()
        if not self._enabled or self._port is None:
            return
        try:
            import requests as req
            resp = req.post(
                f"http://127.0.0.1:{self._port}/api/hooks/mma",
                json=event,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=2,
            )
            if resp.status_code != 200:
                print(f"[PixelReporter] HTTP {resp.status_code} for {event.get('type')} "
                      f"session={event.get('session_id')} body={resp.text[:200]}")
        except Exception as e:
            print(f"[PixelReporter] 연결 실패: {e}")

    # ── 세션 이벤트 ──────────────────────────────────────────────

    def session_start(self, session_id: str, cwd: str | None = None) -> None:
        self._post({
            "session_id": session_id,
            "type": "session_start",
            "cwd": cwd or os.getcwd(),
        })

    def session_end(self, session_id: str) -> None:
        self._post({
            "session_id": session_id,
            "type": "session_end",
        })

    # ── 툴 이벤트 ────────────────────────────────────────────────

    def tool_start(
        self,
        session_id: str,
        tool_name: str,
        tool_id: str | None = None,
        args: dict | None = None,
        is_subagent: bool = False,
    ) -> str:
        """툴 시작 이벤트를 전송하고 tool_id를 반환합니다."""
        tid = tool_id or f"{tool_name}-{uuid.uuid4().hex[:8]}"
        self._post({
            "session_id": session_id,
            "type": "tool_start",
            "tool_id": tid,
            "tool_name": tool_name,
            "args": args or {},
            "is_subagent": is_subagent,
        })
        return tid

    def tool_end(
        self,
        session_id: str,
        tool_id: str,
        tool_name: str = "",
        is_subagent: bool = False,
    ) -> None:
        self._post({
            "session_id": session_id,
            "type": "tool_end",
            "tool_id": tool_id,
            "tool_name": tool_name,
            "is_subagent": is_subagent,
        })

    def turn_end(self, session_id: str) -> None:
        self._post({
            "session_id": session_id,
            "type": "turn_end",
        })


# 전역 싱글턴 — main.py에서 한 번만 초기화해서 재사용
_reporter: PixelReporter | None = None


def get_reporter() -> PixelReporter:
    global _reporter
    if _reporter is None:
        _reporter = PixelReporter()
    return _reporter
