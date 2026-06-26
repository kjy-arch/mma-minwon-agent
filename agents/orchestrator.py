"""
오케스트레이터 Agent — 진짜 멀티에이전트의 핵심

Gemini LLM이 tool_call을 통해 어떤 도구를 언제, 몇 번 쓸지 스스로 결정합니다.
검수 실패 시 재작성 루프도 LLM이 판단합니다.
"""
import json
from openai import OpenAI
from agents.tools import TOOL_SCHEMAS, execute

ORCHESTRATOR_SYSTEM = """당신은 대한민국 정부 민원 처리 총괄 관리자 AI입니다.
주어진 민원을 처리하기 위해 아래 도구들을 적절한 순서와 횟수로 자율적으로 사용하세요.

## 처리 원칙

1. **classify_minwon** 을 가장 먼저 호출하여 민원을 분류하세요.
   - is_processable=false 이면 즉시 finish(status="not_processable")를 호출하세요.

2. **search_laws** 와 **search_past_responses** 로 근거를 수집하세요.
   - 복잡한 민원(complexity="복잡")은 키워드를 달리해 여러 번 검색해도 됩니다.
   - 두 도구를 동시에 호출하면 더 효율적입니다.

3. **write_draft** 로 답변 초안을 작성하세요.
   - 수집된 법령과 과거 답변을 laws_context, past_context에 요약해 전달하세요.

4. **review_draft** 로 초안을 검수하세요.
   - approved=false 이면 피드백(feedback)을 포함해 write_draft를 다시 호출하세요.
   - **최대 2회까지** 재시도할 수 있습니다. 2회 후에도 실패하면 revision_needed로 finish하세요.

5. 최종적으로 반드시 **finish** 를 호출하세요.
   - approved=true → finish(status="approved", final_draft=...)
   - 재시도 실패 → finish(status="revision_needed", final_draft=최선의초안, reason=...)

## 중요
- 모든 처리를 마친 후 finish를 호출하지 않으면 처리가 완료되지 않습니다.
- finish를 호출하면 파이프라인이 종료됩니다."""

MAX_ITERATIONS = 25  # 무한루프 안전장치


def run(
    client: OpenAI,
    model: str,
    minwon_id: str,
    minwon_title: str,
    minwon_content: str,
    laws_db: list[dict],
    responses_db: list[dict],
    step_callback=None,  # UI 실시간 업데이트용 콜백
    pixel_reporter=None,  # PixelReporter 인스턴스 (optional)
    pixel_session_id: str | None = None,  # pixel-agents 세션 ID
) -> dict:
    """
    단일 민원에 대해 오케스트레이터 agentic loop를 실행합니다.

    Returns:
        {
            "id": str,
            "title": str,
            "status": "approved" | "revision_needed" | "not_processable" | "error",
            "final_draft": str | None,
            "reason": str | None,
            "steps": [{"tool": str, "args": dict, "result": dict}],
            "messages": list,  # 전체 대화 기록 (오케스트레이터 사고 추적)
        }
    """
    messages = [
        {"role": "system", "content": ORCHESTRATOR_SYSTEM},
        {
            "role": "user",
            "content": (
                f"민원번호: {minwon_id}\n"
                f"제목: {minwon_title}\n"
                f"본문: {minwon_content[:1200]}"
            ),
        },
    ]

    steps: list[dict] = []
    finish_result: dict | None = None

    for iteration in range(MAX_ITERATIONS):
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=TOOL_SCHEMAS,
            tool_choice="auto",
            temperature=0.1,
        )

        assistant_msg = response.choices[0].message

        # 메시지 히스토리에 추가 (dict로 변환)
        messages.append(assistant_msg.model_dump(exclude_unset=False))

        # tool_call이 없으면 오케스트레이터가 텍스트로 종료 의사를 밝힌 것
        if not assistant_msg.tool_calls:
            break

        # ── 각 tool_call 실행 ──────────────────────────────────
        tool_results = []
        for tc in assistant_msg.tool_calls:
            tool_name = tc.function.name
            try:
                args = json.loads(tc.function.arguments)
            except json.JSONDecodeError:
                args = {}

            # pixel-agents: 서브에이전트 캐릭터 스폰
            tool_id = None
            if pixel_reporter and pixel_session_id:
                tool_id = pixel_reporter.tool_start(
                    pixel_session_id,
                    tool_name,
                    args=args,
                    is_subagent=True,
                )

            # 실제 실행
            result = execute(
                tool_name, args,
                client=client, model=model,
                laws_db=laws_db, responses_db=responses_db,
            )

            # pixel-agents: 서브에이전트 캐릭터 despawn
            if pixel_reporter and pixel_session_id and tool_id:
                pixel_reporter.tool_end(
                    pixel_session_id,
                    tool_id,
                    tool_name=tool_name,
                    is_subagent=True,
                )

            step = {"tool": tool_name, "args": args, "result": result}
            steps.append(step)

            # 실시간 UI 콜백
            if step_callback:
                step_callback(step)

            tool_results.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, ensure_ascii=False),
            })

            if tool_name == "finish":
                finish_result = result

        messages.extend(tool_results)

        # finish가 호출됐으면 루프 종료
        if finish_result is not None:
            break

    # ── 결과 조합 ──────────────────────────────────────────────
    if finish_result:
        return {
            "id": minwon_id,
            "title": minwon_title,
            "status": finish_result.get("status", "error"),
            "final_draft": finish_result.get("final_draft"),
            "reason": finish_result.get("reason"),
            "steps": steps,
            "messages": messages,
        }
    else:
        # finish 없이 루프 종료된 비정상 케이스
        return {
            "id": minwon_id,
            "title": minwon_title,
            "status": "error",
            "final_draft": None,
            "reason": "오케스트레이터가 finish를 호출하지 않고 종료됨",
            "steps": steps,
            "messages": messages,
        }
