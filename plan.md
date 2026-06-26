# mma-minwon-agent × pixel-agents 통합 계획서

> **목적**: Claude Code 없이 mma-minwon-agent(OpenRouter 기반 멀티에이전트)를 pixel-agents 픽셀 오피스로 시각화
> **작성일**: 2026-06-26

---

## 1. 초기 설계 모델

### 아이디어

```
mma-minwon-agent (Python)
  └─ tool call 발생 시 → HTTP POST → pixel-agents 서버
                                          ↓
                               캐릭터 애니메이션 (브라우저)
```

pixel-agents는 원래 Claude Code 훅만 지원하므로,
**새 `mma` HookProvider**를 추가하고 Python 쪽에서 직접 이벤트를 전송하는 방식으로 설계했다.

### 초기 캐릭터 시나리오

```
[오케스트레이터] ─ 메인 캐릭터 (항상 존재)
    │
    ├─ classify_minwon  → [분류 담당] 스폰 → 완료 후 despawn
    ├─ search_laws      → [법령 검색] 스폰 → 완료 후 despawn
    ├─ write_draft      → [초안 작성] 스폰 → 완료 후 despawn
    └─ review_draft     → [검수 담당] 스폰 → 완료 후 despawn
```

### 초기 계획 파일 목록

**pixel-agents (TypeScript)**
1. `server/src/providers/hook/mma/mma.ts` — mma HookProvider 신규
2. `server/src/providers/index.ts` — 1줄 등록
3. `server/src/cli.ts` — mmaProvider 등록

**mma-minwon-agent (Python)**
1. `utils/pixel_reporter.py` — HTTP 이벤트 전송 모듈
2. `main.py` — session_start/end 추가
3. `agents/orchestrator.py` — tool_start/end 연동

---

## 2. 구현 중 발견된 문제 및 수정 이력

---

### 수정 1: httpServer.ts 이벤트 필터

#### 문제

`server/src/httpServer.ts`에 다음 코드가 있었다:

```typescript
// 수정 전
if (event.session_id && event.hook_event_name) {
    options.onHookEvent?.(providerId, event);
}
```

Claude 훅 이벤트는 `hook_event_name` 필드를 사용하지만,
mma 이벤트는 `type` 필드를 사용한다.
이 조건 때문에 **mma 이벤트가 서버에 도달해도 완전히 무시**됐다.

#### 수정

```typescript
// 수정 후
if (event.session_id) {
    options.onHookEvent?.(providerId, event);
}
```

#### 사유

`hook_event_name`은 Claude Code에만 있는 필드다.
provider-agnostic 게이트웨이인 HTTP 엔드포인트에서 특정 provider의 필드명을 강제하는 것은 설계 위반이다.
`session_id`만으로 충분하다.

---

### 수정 2: HookEventHandler 우회 — `handleDirectHookEvent` 신규 추가

#### 문제

초기 계획은 mma 이벤트도 기존 `HookEventHandler.handleEvent()`를 통해 처리하는 것이었다.
하지만 `HookEventHandler`에는 Claude 전용 로직이 깊이 박혀 있었다:

**문제 ①** — provider 하드코딩

```typescript
// hookEventHandler.ts 기존 코드
handleEvent(_providerId: string, event: HookEvent): void {
    // _providerId는 무시됨. 항상 this.provider(claudeProvider)로 정규화
    const normalized = this.provider.normalizeHookEvent(event);
```

providerId가 `mma`여도 `claudeProvider.normalizeHookEvent`를 호출하므로
mma 이벤트 형식(`type` 필드)을 이해하지 못하고 `null`을 반환 → 이벤트 드롭.

**문제 ②** — subagentStart/End 차단

```typescript
// hookEventHandler.ts 기존 코드 (line 336)
case 'subagentStart':
    return this.provider.team ? this.handleSubagentStart(...) : undefined;
case 'subagentEnd':
    return this.provider.team ? this.handleSubagentStop(...) : undefined;
```

`this.provider.team`은 Claude Agent Teams 전용이다.
mma provider는 team이 없으므로 서브에이전트 이벤트가 **조건 자체에서 undefined로 반환**됐다.

**문제 ③** — 부모 tool 조회 실패

```typescript
// hookEventHandler.ts handleSubagentStart 내부
const parentTools = this.getSubagentToolSet();
let parentToolId: string | undefined;
for (const [toolId, toolName] of agent.activeToolNames) {
    if (parentTools.has(toolName)) { parentToolId = toolId; break; }
}
if (!parentToolId) return; // JSONL이 처리할 것으로 가정
```

Claude는 Task 도구가 `activeToolNames`에 이미 있을 때 SubagentStart가 온다.
mma는 JSONL이 없어서 `activeToolNames`가 항상 비어 있으므로 `parentToolId`가 없어 그냥 종료됐다.

#### 수정

`HookEventHandler`를 수정하는 대신, `AgentRuntime`에 **독립적인 직접 처리 경로**를 추가했다.

```typescript
// agentRuntime.ts 추가 코드 (요약)

// 비Claude provider 등록
private readonly directProviders = new Map<string, HookProvider>();
private readonly directSessionMap = new Map<string, number>();

registerProvider(p: HookProvider): void {
    this.directProviders.set(p.id, p);
}

// 라우팅: mma면 직접 처리, 아니면 기존 HookEventHandler
handleHookEvent(providerId: string, event: Record<string, unknown>): void {
    const directProvider = this.directProviders.get(providerId);
    if (directProvider) {
        this.handleDirectHookEvent(directProvider, event);
        return;
    }
    this.hookEventHandler.handleEvent(providerId, event as HookEvent);
}

// mma용 직접 store 조작
private handleDirectHookEvent(provider, rawEvent): void {
    const normalized = provider.normalizeHookEvent(rawEvent);
    // session_start → store.set() → agentCreated 브로드캐스트
    // subagentStart  → store.broadcast({ type: 'subagentToolStart', ... })
    // subagentEnd    → store.broadcast({ type: 'subagentToolDone', ... })
    // turnEnd        → store.broadcast({ type: 'agentToolsClear', ... })
    // sessionEnd     → store.delete()
}
```

#### 사유

`HookEventHandler`는 Claude의 복잡한 세션 관리(JSONL 연동, 팀메이트 라우팅, 지연 버퍼링 등)와 강하게 결합되어 있다.
mma 같은 단순한 provider(JSONL 없음, team 없음, 순수 hook only)를 위해 이 클래스를 수정하면
기존 Claude 동작을 깨뜨릴 위험이 높고, 변경 범위도 불필요하게 커진다.

**대신 `AgentRuntime`에 "direct provider" 개념을 추가**하여:
- 기존 Claude 코드는 전혀 건드리지 않고
- mma 전용 로직은 명확하게 격리된 메서드에 담는다
- 이후 다른 provider(예: LangGraph, CrewAI 등) 추가도 같은 패턴으로 확장 가능

---

### 수정 3: server.json 키 이름 불일치

#### 문제

초기 `pixel_reporter.py`에 다음과 같이 작성했다:

```python
# 수정 전
self._token = data["authToken"]
```

실제 `~/.pixel-agents/server.json`의 구조:

```json
{
  "port": 3100,
  "pid": 19236,
  "token": "...",
  "startedAt": 1782458205350
}
```

키가 `authToken`이 아니라 `token`이었다.
Python 테스트 시 `KeyError: 'authToken'`으로 연결 실패.

#### 수정

```python
# 수정 후
self._token = data.get("authToken") or data.get("token")
```

#### 사유

`authToken`은 픽셀에이전트 내부 변수명에서 가져온 추측값이었다.
실제 파일을 확인하지 않고 사용했던 실수.
두 키를 모두 시도하여 향후 서버가 키 이름을 변경해도 동작하도록 방어적으로 처리했다.

---

### 수정 4: 서브에이전트 캐릭터 스폰 안 됨 — `subagentToolStart` → `agentToolStart` + 역량 브로드캐스트

#### 문제

mma 에이전트는 실행되지만 브라우저에서 서브에이전트 캐릭터(민원 분류 중, 법령 검색 중 등)가 스폰되지 않았다.

원인 1 — **`providerCapabilities` 메시지에 mma 툴이 누락**

```typescript
// clientMessageHandler.ts 수정 전
send({
  type: 'providerCapabilities',
  readingTools: [...claudeProvider.readingTools],
  subagentToolNames: [...claudeProvider.subagentToolNames],  // Claude 전용만 포함
});
```

웹뷰의 `isSubagentToolName('classify_minwon')` 는 `providerCaps.subagentToolNames`를 보는데, 이 Set에는 Claude의 `Task`, `Agent` 등만 들어 있었다. mma 툴은 없으므로 false → 서브캐릭터 생성 조건 불충족.

원인 2 — **잘못된 브로드캐스트 타입**

```typescript
// agentRuntime.ts 수정 전 — subagentStart case
this.store.broadcast({ type: 'subagentToolStart', id, parentToolId, toolId, status });
```

웹뷰의 `subagentToolStart` 핸들러는 `os.getSubagentId(id, parentToolId)`로 이미 존재하는 서브캐릭터를 찾아 툴 상태를 업데이트한다. JSONL 경로로 생성된 서브캐릭터가 없으므로 `getSubagentId`가 null → 아무 일도 안 함.

서브캐릭터를 **생성**하는 건 `agentToolStart` 핸들러의 `isSubagentToolName(toolName)` 조건이다.

#### 수정

**`agentRuntime.ts`** — `getProviderCapabilities()` 추가 (직접 등록된 모든 provider 병합):

```typescript
// 수정 후 — AgentRuntime에 추가
getProviderCapabilities(): { readingTools: string[]; subagentToolNames: string[] } {
  const reading = new Set(this.provider.readingTools);
  const subagent = new Set(this.provider.subagentToolNames);
  for (const p of this.directProviders.values()) {
    for (const t of p.readingTools) reading.add(t);
    for (const t of p.subagentToolNames) subagent.add(t);
  }
  return { readingTools: [...reading], subagentToolNames: [...subagent] };
}
```

**`agentRuntime.ts`** — `subagentStart` case를 `agentToolStart` 브로드캐스트로 변경:

```typescript
// 수정 전
this.store.broadcast({ type: 'subagentToolStart', id: agentId, parentToolId, toolId, status });

// 수정 후
this.store.broadcast({
  type: 'agentToolStart',
  id: agentId,
  toolId,
  toolName,
  status,
  permissionActive: false,
});
```

**`clientMessageHandler.ts`** — `providerCapabilities`를 runtime에서 병합하여 전송:

```typescript
// 수정 전
send({
  type: 'providerCapabilities',
  readingTools: [...claudeProvider.readingTools],
  subagentToolNames: [...claudeProvider.subagentToolNames],
});

// 수정 후
send({ type: 'providerCapabilities', ...runtime.getProviderCapabilities() });
```

#### 사유

웹뷰는 서버가 전송한 `providerCapabilities` 메시지로 툴 분류 테이블(`providerCaps`)을 초기화한다.
이 테이블이 없으면 어떤 tool도 서브에이전트 생성 조건(`isSubagentToolName`)을 통과하지 못한다.
또한 서브캐릭터 생성은 `agentToolStart`만 담당하고 `subagentToolStart`는 상태 업데이트만 한다는
구조적 사실을 CLAUDE.md 주석으로 파악하여 브로드캐스트 타입도 함께 수정했다.

---

## 3. 최종 아키텍처

```
브라우저 (http://127.0.0.1:3100)
    ↑ WebSocket
pixel-agents 서버 (node dist/cli.js)
    │
    ├─ POST /api/hooks/claude  → HookEventHandler (기존 Claude 흐름)
    └─ POST /api/hooks/mma     → handleDirectHookEvent (신규 직접 흐름)
                                        ↑
                               utils/pixel_reporter.py
                                        ↑
                               agents/orchestrator.py
                                        ↑
                               python main.py
```

### 이벤트 흐름

| Python 이벤트 | mma.ts 정규화 | AgentRuntime 처리 | 브라우저 결과 |
|---|---|---|---|
| `session_start` | `sessionStart` | `store.set()` | 오케스트레이터 캐릭터 스폰 |
| `tool_start` (is_subagent=true) | `subagentStart` | `broadcast(subagentToolStart)` | 서브에이전트 캐릭터 스폰 |
| `tool_end` (is_subagent=true) | `subagentEnd` | `broadcast(subagentToolDone)` | 서브에이전트 캐릭터 despawn |
| `turn_end` | `turnEnd` | `broadcast(agentToolsClear)` | 오케스트레이터 waiting 상태 |
| `session_end` | `sessionEnd` | `store.delete()` | 오케스트레이터 캐릭터 despawn |

### 한국어 툴 상태 표시

| Python tool_name | 픽셀 UI 표시 |
|---|---|
| `classify_minwon` | 민원 분류 중 |
| `search_laws` | 법령 검색 중 |
| `search_past_responses` | 유사 사례 검색 중 |
| `write_draft` | 초안 작성 중 |
| `review_draft` | 초안 검수 중 |
| `finish` | 처리 완료 |

---

## 4. 변경 파일 요약

### pixel-agents

| 파일 | 변경 유형 | 내용 |
|---|---|---|
| `server/src/providers/hook/mma/mma.ts` | 신규 | mma HookProvider (정규화, 한국어 포맷) |
| `server/src/providers/index.ts` | 추가 | mmaProvider export 1줄 |
| `server/src/agentRuntime.ts` | 추가 | `registerProvider`, `handleDirectHookEvent` |
| `server/src/httpServer.ts` | 수정 | 이벤트 필터 완화 (`hook_event_name` 조건 제거) |
| `server/src/cli.ts` | 수정 | `runtime.registerProvider(mmaProvider)` 1줄 추가 |

### mma-minwon-agent

| 파일 | 변경 유형 | 내용 |
|---|---|---|
| `utils/pixel_reporter.py` | 신규 | HTTP 이벤트 전송 모듈, 싱글턴 |
| `main.py` | 수정 | `session_start/end` + reporter 초기화 |
| `agents/orchestrator.py` | 수정 | tool_call마다 `tool_start/end` 이벤트 전송 |

---

## 5. 실행 방법

```powershell
# Terminal 1 — 픽셀 오피스 서버
cd "C:\Users\somes\OneDrive\Desktop\pixel-agents"
node dist/cli.js
# → http://127.0.0.1:3100 브라우저에서 열기

# Terminal 2 — 민원 에이전트
cd "C:\_claude\my-test-claudecode-1\mma-minwon-agent"
python main.py --limit 1
```
