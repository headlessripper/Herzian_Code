# Alpha Code desktop app, Plan 2: the UI on mock data. Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `desktop/`, a Tauri 2 app named "Alpha Code". Every one of the 21 approved Claude Design boards should be a working screen. The UI talks JSON-RPC 2.0 over one WebSocket to a TypeScript mock backend that plays a realistic long job. The Rust side does the real work on this computer: terminal, files, hardware, keep-awake, downloads, screenshots, notifications and the browser.

**Architecture:**
- The visual source of truth is the approved stylesheet `ac.css`. It holds 4 themes and every component class. It is copied in as is, and React components use its class names, so screens match the boards without a second translation into Tailwind. Tailwind is only for layout glue.
- All backend data goes through one typed contract (`src/contract/`), behind a `Backend` interface. The mock implements that interface, and later `python -m Alpha_Code serve` will implement it too.
- The UI never imports mock data.
- The Rust commands are copied and adapted from Aretlyx (`C:\Users\nateg\Documents\Reclip\src-tauri\src`).

**Tech Stack:**
- Frontend: Tauri 2.12, React 18.3, TypeScript 5.6, Vite 6, Tailwind 3.4, framer-motion 12, lucide-react 0.475, `@xyflow/react` 12, zustand 5.
- Panes and canvases: `@xterm/xterm` 5 + `@xterm/addon-fit`, `sigma` 3 + `graphology`, `highlight.js` 11, `diff` 7.
- Fonts and tests: `@fontsource/*` fonts, vitest 2 + Testing Library, `ws` + `tsx` (mock server).
- Rust: `portable-pty`, `xcap`, `sysinfo` 0.33, `tauri-plugin-notification`.

**Spec:** `docs/superpowers/specs/2026-11-05-alpha-code-desktop-ui-design.md`. The boards are the visual spec:
- Published: https://claude.ai/artifact/CNw2Un18xrh2efzwYfLiur (version 1794289145-37b9).
- Copied into `desktop/design/` in Task 1.

## Global Constraints

- **Branch:** work on `Alpha_Code`. If it does not exist yet (Plan 1 not started), create it from `phase15e-goals-decisions`. Nothing is pushed.
- **Product and window:**
  - Product name "Alpha Code", identifier `com.alpha.code`, window label `main`.
  - Frameless (`decorations: false`, `shadow: true`).
  - Size 1440×900; minimum 1100×700.
- **Copy, don't share:** code from Aretlyx is copied into `desktop/`. There is no import from, path to, or dependency on the Reclip repo.
- **The UI never lies:**
  - Components get data only through `useBackend()` / the store, never from `mock/`.
  - A test (Task 2) fails if any file under `desktop/src/` imports from `desktop/mock/`.
- **Nothing widens permissions without the person's click:**
  - The UI never sends any of these without a confirm step the person clicks: `permission.answer` with `"always"`, a folder access upgrade, `settings.set` of a widening key (Task 15), or `changes.push` / `changes.pr`.
- **Every tunable lives in `desktop/.env`, as Vite env vars with code defaults:**
  - `VITE_ALPHA_CODE_URL=ws://127.0.0.1:7841`
  - `VITE_ALPHA_CODE_RPC_TIMEOUT_MS=15000`
  - `VITE_ALPHA_CODE_RECONNECT_MAX_MS=10000`
  - `VITE_ALPHA_CODE_FILE_VIEW_MAX_BYTES=1048576`
  - `VITE_ALPHA_CODE_TERM_SCROLLBACK=10000`
  - `ALPHA_CODE_MOCK_PORT=7841`
  - Each is read once, in `src/lib/env.ts` (mock: `mock/env.ts`). Tests use the code defaults.
- **Dev ports:**
  - Vite dev on port 1430 (Aretlyx uses 1420), `strictPort: true`.
  - Mock on 7841.
- **Fonts are bundled** with `@fontsource` (the app works offline). There are no Google Fonts links in the app.
- **Line endings:**
  - LF for every file written (`newline="\n"`).
  - `desktop/.gitattributes` holds `* text=auto eol=lf`.
- **Git ignores:** `desktop/node_modules`, `desktop/dist`, `desktop/src-tauri/target`, `desktop/src-tauri/gen`.
- **Native code has a browser fallback:** `npm run dev` in a plain browser must work against the mock.
  - Every Rust-backed feature goes through `src/native/` with an `isTauri()` fallback.
  - The fallback renders the pane's "desktop app only" state; it never fakes data.
- **Rust file and process access is limited to the This PC folders** (Task 12), and checked in Rust after canonicalising paths. The UI's checks do not count.
- **Commands:**
  - `cd desktop && npm test` (vitest)
  - `npm run typecheck`
  - `cd desktop/src-tauri && cargo test`
  - `npm run mock` (mock server)
  - `npm run dev`
  - `npm run tauri dev`
- **Visual check:** after any task that builds a screen, open it at 1440×900 next to its board in `desktop/design/boards/` and fix what differs. Use the in-app browser and the `alpha-desktop` entry in `.claude/launch.json`.
- **Copy:** the text in the boards is the text in the app. Sentence case. No em dashes in UI copy.

## Review Focus

1. **The backend is down or the socket drops mid-job:**
   - Pending requests reject with `RpcError("disconnected")`.
   - A banner says "Alpha Code isn't running. Retrying…".
   - It reconnects with backoff up to `RECONNECT_MAX_MS`.
   - On reconnect it re-subscribes and refetches the open session.
   - An open permission ask is shown again, not lost. (Test in Task 2 and Task 5.)
2. **Paths that escape the This PC folders:** `..\..`, another drive, a UNC path, a symlink or junction out of the folder, or a path differing only by case.
   - The Rust `fs_*`, `pty_open` and `shot_*` save commands refuse these with `"outside allowed folders"`.
   - (Rust tests in Task 8 and Task 9.)
3. **The same permission ask answered twice** (OS notification button + in-app button, or a double click):
   - Exactly one `permission.answer` is sent.
   - The second shows the recorded answer.
   - (Test in Task 5 and Task 13.)
4. **Large content:**
   - A 5 MB file opens as "Too large to show here" with Reveal.
   - 50,000 lines of terminal output stay within the scrollback.
   - A 5,000-node memory graph still renders and pans.
   - (Tests in Task 8, Task 9 and Task 11.)
5. **A widening setting arrives from the backend, not the person** (an `event` of type `settings.changed` setting `code.allowBypass: true`):
   - The client store keeps the old value.
   - It shows "Alpha tried to change a permission setting; it was ignored".
   - (Test in Task 15.)

---

## File structure (all under `desktop/`)

```
package.json  vite.config.ts  tailwind.config.js  postcss.config.mjs  tsconfig.json  index.html  .env  .gitattributes  README.md
design/boards/*.dc.html, design/canvas.json        # the 21 approved boards, read-only reference
src/main.tsx  src/App.tsx                          # mounts providers + router
src/styles/ac.css                                  # the approved stylesheet, verbatim + fixes
src/styles/index.css                               # @fontsource imports, tailwind layers, ac.css import
src/lib/env.ts  src/lib/theme.ts  src/lib/icons.tsx  src/lib/format.ts
src/contract/types.ts  src/contract/methods.ts  src/contract/events.ts   # the UI-backend contract
src/rpc/client.ts  src/rpc/transport.ts  src/rpc/BackendProvider.tsx     # JSON-RPC 2.0 over WS
src/store/*.ts                                     # zustand slices fed by the backend
src/native/*.ts                                    # Tauri invoke wrappers with browser fallbacks
src/shell/{Rail,Sidebar,TopBar,Banner,AppFrame}.tsx
src/session/{SessionView,MissionBar,JobRecord,Conversation,Turn*,Composer}.tsx
src/newsession/NewSession.tsx
src/panes/{Dock,TerminalPane,ChangesPane,BrowserPane,FilesPane,TasksPane,SideChatPane}.tsx
src/canvases/{CanvasFrame,AgentsCanvas,ToolsCanvas,MemoryCanvas}.tsx
src/bubble/{WindowBubble,TopLayer,PanelFrame,ThisPcPanel,DownloadsPanel,BridgePanel,TasksPanel}.tsx
src/overlays/{ScreenshotOverlay,CortexModal,Confirm}.tsx
src/settings/{SettingsModal,tabs/*.tsx,schema.ts}
mock/{env,backend,server,scenario,memory-graph}.ts  # the mock backend
src-tauri/{Cargo.toml,tauri.conf.json,build.rs,capabilities/default.json,icons/*}
src-tauri/src/{main,lib,folders,fs,pty,hw,awake,downloads,shot,browser,notify}.rs
```

---

### Task 1: Scaffold, design source and themes

**Files:**
- Create:
  - Root: `desktop/package.json`, `vite.config.ts`, `tailwind.config.js`, `postcss.config.mjs`, `tsconfig.json`, `tsconfig.node.json`, `index.html`, `.env`, `.gitattributes`, `README.md`.
  - Styles: `src/styles/ac.css`, `src/styles/index.css`.
  - Source: `src/lib/env.ts`, `src/lib/theme.ts`, `src/lib/icons.tsx`, `src/main.tsx`, `src/App.tsx`.
  - Tests: `src/test/setup.ts`, `src/lib/theme.test.ts`.
  - Tauri: `src-tauri/*` (Cargo.toml, tauri.conf.json, build.rs, capabilities/default.json, src/main.rs, src/lib.rs, icons).
  - Design copy: `design/boards/*.dc.html`, `design/canvas.json`.
- Modify: root `.gitignore` (desktop ignores); `.claude/launch.json` (add `alpha-desktop`: `npm --prefix desktop run dev`, port 1430; and `alpha-mock`: `npm --prefix desktop run mock`).

**Interfaces:**
- Produces:
  - `type ThemeName = "ember" | "aretlyx" | "tide" | "paper"` and `type Density = "comfortable" | "compact"`.
  - `type Appearance = { theme: ThemeName | "system"; density: Density; fontScale: number; transcriptWidth: number; bubbleSize: number; bubbleEdge: "left" | "right"; motion: "full" | "reduced" }`.
  - `DEFAULT_APPEARANCE`: `theme "ember"`, `density "comfortable"`, `fontScale 1`, `transcriptWidth 760`, `bubbleSize 44`, `bubbleEdge "right"`, `motion "full"`.
  - `loadAppearance(): Appearance` and `saveAppearance(a: Appearance): void`. Both use localStorage key `alpha-code-appearance`, wrapped in try/catch.
  - `applyAppearance(a: Appearance, root = document.documentElement): void`.
    - Sets the class `t-<theme>`. `"system"` maps to `paper` when `prefers-color-scheme: light`, else `ember`.
    - Sets `data-density` and `data-motion`.
    - Sets `--font-scale` and `--transcript-w`.
  - `Icon({ name, size?, className? })`: lucide-react icons by the names `gen_screens.py` used (`P` dict). One map: `ICONS: Record<IconName, LucideIcon>`.
  - `env`, with the keys from Global Constraints.

- [ ] **Step 1: Create or switch branch.** `git switch Alpha_Code`; if that fails, `git switch -c Alpha_Code phase15e-goals-decisions`.

- [ ] **Step 2: Copy the design source.**
  - Copy every `*.dc.html` and `canvas.json` from `C:\Users\nateg\AppData\Local\Temp\claude\e99e6f36b61bed6a\a744b261-ad7b-499f-a4d9-d49aaaeb8b90\scratchpad\screens\project\` to `desktop/design/boards/` (canvas.json goes to `desktop/design/`).
  - Copy `ac.css` to `desktop/src/styles/ac.css`.
  - If the scratchpad is gone, download them from the published artifact. Use the Artifact tool, `read` with `paths`.
  - In `ac.css`:
    - Remove the Google Fonts `@import`, if there is one.
    - Remove the rules that size `.app` to the board (`100vw×100vh`, radius 18, border).
    - Replace them with `.app{position:fixed;inset:0;}`, because the window is the frame.

- [ ] **Step 3: Scaffold the frontend.**
  - Put Reclip's versions in `package.json` for `react`, `react-dom`, `@tauri-apps/api`, `@tauri-apps/plugin-dialog`, `@tauri-apps/plugin-opener`, `@xyflow/react`, `framer-motion`, `lucide-react`, `clsx`, `tailwind-merge`, `tailwindcss`, `vite`, `vitest`, `jsdom`, `@testing-library/*` and `typescript`. Add the new deps from the Tech Stack.
  - Scripts:
    - `dev` = `vite --port 1430 --strictPort`
    - `build` = `tsc && vite build`
    - `test` = `vitest run`
    - `typecheck` = `tsc --noEmit`
    - `mock` = `tsx mock/server.ts`
    - `tauri` = `tauri`
  - Vite: alias `@` = `src`; vitest uses `jsdom` with `src/test/setup.ts`, `css: false`.
  - Tailwind:
    - `content: ["./index.html","./src/**/*.{ts,tsx}"]`.
    - `preflight: false`, so ac.css owns the base styles.
    - Colours map to the ac.css variables (`acc: "var(--acc)"`, `text: "var(--text)"`, `text-2`, `text-3`, `ok`, `bad`, `wait`, `mind`).

- [ ] **Step 4: Write the failing test** `src/lib/theme.test.ts`:

```ts
test("applies theme class and vars", () => {
  applyAppearance({ ...DEFAULT_APPEARANCE, theme: "tide", density: "compact", transcriptWidth: 680 });
  const r = document.documentElement;
  expect(r.classList.contains("t-tide")).toBe(true);
  expect(r.classList.contains("t-ember")).toBe(false);
  expect(r.dataset.density).toBe("compact");
  expect(r.style.getPropertyValue("--transcript-w")).toBe("680px");
});
test("system follows prefers-color-scheme", () => {
  window.matchMedia = ((q: string) => ({ matches: q.includes("light") })) as any;
  applyAppearance({ ...DEFAULT_APPEARANCE, theme: "system" });
  expect(document.documentElement.classList.contains("t-paper")).toBe(true);
});
test("load survives blocked storage", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
  expect(loadAppearance()).toEqual(DEFAULT_APPEARANCE);
});
```

- [ ] **Step 5: Run it and confirm it fails.** `cd desktop && npm install && npx vitest run src/lib/theme.test.ts` should FAIL (module not found).

- [ ] **Step 6: Implement `src/lib/theme.ts`, `env.ts`, `icons.tsx`, `main.tsx` and `App.tsx`.**
  - `App` renders `<div className="app">` with a placeholder `Alpha Code`.
  - `main.tsx` calls `applyAppearance(loadAppearance())` before the first render.

- [ ] **Step 7: Scaffold Tauri.**
  - Copy Reclip's `src-tauri` Cargo, `build.rs` and icons.
  - Rename the crate to `alpha_code` (lib `alpha_code_lib`).
  - Keep `tauri-plugin-dialog`, `opener` and `single-instance`. Drop deep-link and android.
  - Use tauri features `["protocol-asset", "unstable"]`. `unstable` is for child webviews in Task 10.
  - `tauri.conf.json`:
    - productName "Alpha Code", identifier `com.alpha.code`, devUrl `http://localhost:1430`.
    - The window from Global Constraints.
  - Capabilities: windows `["main", "pane-*"]`, plus Reclip's window permissions plus `core:window:allow-request-user-attention` and `core:webview:allow-create-webview-window`.
  - `lib.rs` has an empty `generate_handler![]`, which later tasks fill.

- [ ] **Step 8: Verify.**
  - `npm test` passes.
  - `npm run typecheck` is clean.
  - `cd src-tauri && cargo check` passes.
  - `npm run dev` opens at :1430 with the Ember background.

- [ ] **Step 9: Commit.**

```bash
git add .gitignore .claude/launch.json desktop
git commit -m "feat(desktop): scaffold Alpha Code app, approved boards and ac.css themes"
```

---

### Task 2: The contract and the JSON-RPC client

**Files:**
- Create: `src/contract/types.ts`, `src/contract/methods.ts`, `src/contract/events.ts`, `src/rpc/transport.ts`, `src/rpc/client.ts`, `src/rpc/BackendProvider.tsx`.
- Test: `src/rpc/client.test.ts`, `src/contract/no-mock-imports.test.ts`.

**Interfaces:**
- Produces (`types.ts`). These are the only data shapes the UI knows:
  - **Sessions:**
    - `SessionStatus = "running"|"waiting"|"review"|"done"|"failed"|"idle"`
    - `PermissionMode = "plan"|"default"|"accept-edits"|"bypass"`
    - `PermissionChoice = "once"|"always"|"deny"`
    - `CortexRef { id: string; label: string; where: "local"|"remote"|"frontier"; fitsGpu?: boolean; costPerMTok?: number }`
    - `SessionSummary { id; title; project; status: SessionStatus; pinned: boolean; archived: boolean; updatedAt: string; elapsed: string }`
    - `Proposal { id; title; why; project }`
  - **Mission and job record:**
    - `Criterion { id; label; command; last: "pass"|"fail"|"unknown" }`
    - `Mission { objective; criteria: Criterion[]; plan: { steps: string[]; current: number }; now: string; step: number; maxSteps: number; costUsd: number; minutes: number; maxMinutes: number; cortex: CortexRef; counts: { decisions: number; constraints: number; specialists: number } }`
    - `RecordKind = "constraint"|"decision"|"failure"|"procedure"|"investigation"`
    - `RecordStatus = "reliable"|"outdated"|"contradicted"|"unverified"|"confirmed"`
    - `RecordEntry { id; kind: RecordKind; text; by: string; step: number; status: RecordStatus; pinned?: boolean }`
  - **Turns:**
    - `Turn` is a union on `kind`:
      - `{kind:"user"; id; text}`
      - `{kind:"alpha"; id; step; text}`
      - `{kind:"tool"; id; step; tool; target; ms; expected; got; surprise: boolean; replanned?: string}`
      - `{kind:"decision"; id; entry: RecordEntry}`
      - `{kind:"ask"; id; askId; step; title; reason; command; answered?: PermissionChoice}`
    - `Session { summary: SessionSummary; mission: Mission; turns: Turn[]; mode: PermissionMode; branch: string; worktree: string; record: RecordEntry[] }`
  - **Changes:**
    - `DiffLine { t: " "|"+"|"-"; s: string }`
    - `Hunk { id; header; lines: DiffLine[]; state: "pending"|"accepted"|"reverted" }`
    - `FileChange { path; status: "M"|"A"|"D"; add: number; del: number; hunks: Hunk[] }`
    - `PrState { url?: string; ci?: "pending"|"pass"|"fail"; draft: boolean } | null`
  - **Tasks:** `BgTask { id; sessionId; title; kind: "server"|"tests"|"watcher"|"subagent"; status: "running"|"done"|"failed"|"stopped"; keepAwake: boolean; tail: string[] }`
  - **Agents:**
    - `AgentState = "running"|"blocked"|"waiting"|"done"|"failed"|"resting"`
    - `Agent { id; role; cortex: string; objective; step; maxSteps; track: [number, number]; state: AgentState; spawnedBy?: string; tools: string[]; keeps?: string; jobs?: number }`
    - `SharedEntry = RecordEntry & { writtenBy: string; readBy: string[] }`
    - `AgentGraph { agents: Agent[]; entries: SharedEntry[] }`
  - **Tools:**
    - `ForgeStage = "proposed"|"tested"|"judged"|"registered"|"in-use"|"retired"`
    - `ToolNode { id; name; kind: "builtin"|"forged"|"plugin"|"trial"; version?: string; perms: string; uses: number; asPredicted: number|null; tests?: [number, number]; stage: ForgeStage; history: { version: string; date: string; note: string }[]; createdBy?: string; helped: string[] }`
  - **Memory:**
    - `MemKind = "person"|"fact"|"decision"|"procedure"|"project"|"episode"`
    - `MemSource = "lived"|"told"|"read"|"inferred"`
    - `MemNode { id; label; kind: MemKind; source: MemSource; strength: number; stale: boolean; project?: string; born: string; changedBySleep?: boolean; contradicted?: boolean }`
    - `MemEdge { a: string; b: string }`
    - `MemGraph { nodes: MemNode[]; edges: MemEdge[]; asOf: string }`
    - `WhyStep { text; source: MemSource; where: string; when: string }`
  - **Downloads:** `Download { id; name; source; why; sizeBytes: number; doneBytes: number; state: "asked"|"running"|"done"|"failed"|"cancelled"; sessionId?: string }`
  - **Settings:**
    - `Settings = Record<string, boolean|string|number|string[]>`
    - `Connector { id; name; kind: "mcp"|"plugin"|"skill"|"connector"; enabled: boolean; tools: string[]; perms: string; note?: string }`
    - `Identity { name; persona; values: string[] }`
- Produces (`methods.ts`): `interface Methods`, mapping the method name to `[params, result]`. These are the method names that `serve` must implement later:
  - **Sessions:**
    - `session.list: [{}, {sessions: SessionSummary[]; proposals: Proposal[]}]`
    - `session.get: [{id}, Session]`
    - `session.create: [{objective; project; cortexId; mode}, {id}]`
    - `session.fork: [{id; fromTurnId}, {id}]`
    - `session.update: [{id; title?; pinned?; archived?}, SessionSummary]`
    - `session.delete: [{id}, {}]`
    - `session.send: [{id; text; attachments: string[]}, {}]`
    - `session.pause: [{id}, {}]`
    - `session.resume: [{id}, {}]`
    - `session.setMode: [{id; mode}, {}]`
  - **Proposals:**
    - `proposal.accept: [{id}, {sessionId}]`
    - `proposal.dismiss: [{id}, {}]`
  - **Permissions and decisions:**
    - `permission.answer: [{sessionId; askId; choice: PermissionChoice}, {}]`
    - `decision.pin: [{sessionId; entryId; pinned}, {}]`
    - `decision.overrule: [{sessionId; entryId; constraint: string}, RecordEntry]`
  - **Cortex:**
    - `cortex.list: [{}, CortexRef[]]`
    - `cortex.switch: [{sessionId; cortexId}, {}]`
  - **Changes:**
    - `changes.list: [{sessionId}, {files: FileChange[]; pr: PrState}]`
    - `changes.hunk: [{sessionId; path; hunkId; action: "accept"|"revert"}, {}]`
    - `changes.commit: [{sessionId; message}, {sha}]`
    - `changes.push: [{sessionId}, {}]`
    - `changes.pr: [{sessionId; draft}, {url}]`
    - `changes.land: [{sessionId}, {}]`
  - **Tasks:**
    - `tasks.list: [{sessionId?}, BgTask[]]`
    - `tasks.stop: [{id}, {}]`
    - `tasks.keepAwake: [{id; on}, {}]`
  - **Side chat:**
    - `sidechat.history: [{sessionId}, {role:"user"|"alpha"; text}[]]`
    - `sidechat.send: [{sessionId; text}, {}]`
    - `sidechat.toSession: [{sessionId; text}, {}]`
  - **Agents:**
    - `agents.graph: [{sessionId}, AgentGraph]`
    - `agents.stop: [{sessionId; agentId}, {}]`
    - `agents.wake: [{sessionId; agentId}, {}]`
  - **Tools:**
    - `tools.list: [{}, ToolNode[]]`
    - `tools.review: [{toolId; verdict: "approve"|"reject"}, {}]`
  - **Memory:**
    - `memory.graph: [{scope: "me"|"session"|"all"; sessionId?; at?: string}, MemGraph]`
    - `memory.why: [{nodeId}, WhyStep[]]`
    - `memory.correct: [{nodeId; text}, MemNode]`
    - `memory.forget: [{nodeId}, {}]`
    - `memory.merge: [{a; b}, MemNode]`
    - `memory.export: [{}, {markdown: string}]`
    - `memory.import: [{text: string; from: string}, {added: number}]`
  - **Downloads:**
    - `downloads.list: [{}, Download[]]`
    - `downloads.answer: [{id; allow: boolean}, {}]`
  - **Settings and customisation:**
    - `settings.get: [{}, Settings]`
    - `settings.set: [{key; value}, Settings]`
    - `identity.get: [{}, Identity]`
    - `connectors.list: [{}, Connector[]]`
    - `connectors.toggle: [{id; enabled}, {}]`
  - **Events:** `events.subscribe: [{sessionId?: string}, {}]`
- Produces (`events.ts`): `AppEvent`, a union on `type`, delivered as JSON-RPC notifications `{"jsonrpc":"2.0","method":"event","params":AppEvent}`:
  - `{type:"session.summary"; summary}`
  - `{type:"mission"; sessionId; mission}`
  - `{type:"turn"; sessionId; turn: Turn}`, which appends a turn or replaces one with the same id.
  - `{type:"record"; sessionId; entry}`
  - `{type:"agents"; sessionId; graph}`
  - `{type:"memory.recalled"; sessionId; nodeIds: string[]}`
  - `{type:"task"; task}`
  - `{type:"download"; download}`
  - `{type:"terminal.command"; sessionId; command: string; cwd: string}`
  - `{type:"changes"; sessionId}`
  - `{type:"settings.changed"; key; value}`
  - `{type:"notify"; sessionId; title; body; askId?: string}`
- Produces (`client.ts`):
  - `class RpcError extends Error { code: number | "disconnected" | "timeout" }`
  - `interface Transport { send(text: string): void; onMessage(cb: (text: string) => void): void; onState(cb: (s: "open"|"closed") => void): void; close(): void }`
  - `createWsTransport(url: string): Transport` (in `transport.ts`). It reconnects with exponential backoff: 250 ms, doubling, capped at `env.RECONNECT_MAX_MS`.
  - `class RpcClient`, built with `new RpcClient(t: Transport, timeoutMs = env.RPC_TIMEOUT_MS)`:
    - `call<M extends keyof Methods>(method: M, params: Methods[M][0]): Promise<Methods[M][1]>`
    - `onEvent(cb: (e: AppEvent) => void): () => void`
    - `onState(cb): () => void`
    - `state: "open"|"closed"`
- Produces (`BackendProvider.tsx`):
  - `<BackendProvider client={RpcClient}>`
  - `useBackend(): RpcClient`
  - `useConnection(): "open"|"closed"`

- [ ] **Step 1: Write the failing tests** `src/rpc/client.test.ts`. Use a `FakeTransport` that records sent frames and lets the test push frames in.

```ts
test("call resolves by id", async () => {
  const t = new FakeTransport(); const c = new RpcClient(t);
  const p = c.call("session.get", { id: "s1" });
  const req = JSON.parse(t.sent[0]); expect(req).toMatchObject({ jsonrpc: "2.0", method: "session.get", params: { id: "s1" } });
  t.push(JSON.stringify({ jsonrpc: "2.0", id: req.id, result: { ok: 1 } }));
  await expect(p).resolves.toEqual({ ok: 1 });
});
test("error frame rejects with code", async () => { /* push {error:{code:-32601,message:"x"}} -> RpcError code -32601 */ });
test("timeout rejects", async () => { vi.useFakeTimers(); /* advance 15000 -> RpcError code "timeout" */ });
test("disconnect rejects pending and reports closed", async () => { /* t.setState("closed") -> pending rejects code "disconnected", c.state === "closed" */ });
test("events reach subscribers and unsubscribe works", () => { /* push method:"event" -> cb called once; after unsub, not called */ });
test("reconnect re-sends events.subscribe", () => { /* t.setState("closed"); t.setState("open") -> last sent frame method === "events.subscribe" */ });
test("garbage frame is ignored", () => { /* t.push("not json") does not throw */ });
```

  - `src/contract/no-mock-imports.test.ts`: walk `src/` with `fs.readdirSync(..., {recursive:true})` and assert that no `.ts`/`.tsx` file matches `/from\s+["'][^"']*mock\//`.

- [ ] **Step 2: Run them and confirm they fail.** `npx vitest run src/rpc src/contract` should FAIL.

- [ ] **Step 3: Implement the contract files, the transport, the client and the provider.**
  - The client keeps the last `events.subscribe` params and re-sends them when the socket reopens.

- [ ] **Step 4: Run the tests and confirm they pass.**

- [ ] **Step 5: Commit.** `feat(desktop): UI-backend JSON-RPC contract and client`

---

### Task 3: The mock backend

**Files:**
- Create: `mock/env.ts`, `mock/scenario.ts`, `mock/memory-graph.ts`, `mock/backend.ts`, `mock/server.ts`.
- Test: `mock/backend.test.ts` (in the vitest include list: `["src/**/*.test.*","mock/**/*.test.*"]`).

**Interfaces:**
- Consumes: `Methods` and `AppEvent` (Task 2).
- Produces:
  - `createMockBackend(opts?: { clock?: () => number; speed?: number }): MockBackend`, where `MockBackend { handle(method: string, params: unknown): Promise<unknown>; onEvent(cb: (e: AppEvent) => void): () => void; play(): void; stop(): void }`.
    - An unknown method throws `{code: -32601}`.
    - Bad params throw `{code: -32602}`.
  - `createMemoryTransport(backend: MockBackend): Transport`. It speaks JSON-RPC frames in-process, for tests and for the browser dev fallback `?mock=inproc`.
  - `buildMemoryGraph(seed: number, n: number): MemGraph`. It is deterministic: the same seed gives the same graph.
  - `mock/server.ts`: a `ws` server on `127.0.0.1:${ALPHA_CODE_MOCK_PORT}` that wraps `createMockBackend()`. It prints `mock backend on ws://127.0.0.1:7841`.
- The scenario (`scenario.ts`) holds the boards' own data, verbatim. The boards' text is the fixture:
  - **Sessions** (ids `csv`, `httpx`, `flaky`, `macos`, `proof`, `soak`; proposal `prune`):
    - "CSV importer: quoted newlines": running, pinned, 38m, project Alpha_Project, branch `alpha-code/20261110-0412`, cortex `qwen2.5-coder:7b` local, mode default ("Ask first").
    - "Upgrade httpx to 0.28": waiting, pinned, 2m.
    - Today: "Flaky test in test_people" 3h, "Port the bridge to macOS" 5h.
    - This week: "Proof run: harder claims" Mon, "Memory soak, 90 days" Sun.
    - Proposal: "Prune 6 stale worktrees".
  - **Mission:**
    - Step 41/200, plan 4/7.
    - Objective: "Make the CSV importer accept quoted newlines without breaking the public API".
    - Criteria: `pytest tests/io` pass, `pytest tests/api` fail, `ruff check` unknown.
    - Now: "fix the tokenizer's quote state".
    - Counts: 3 decisions, 1 constraint, 2 specialists.
    - Spend: $0.00, 38/60 min.
  - **Turns:** the Main board in order: user, alpha step 38, edit card, run_tests surprise card with its Replanned line, decision chip, and the step-41 ask for `uv pip install pytest-benchmark==5.1.0`.
  - **The other boards:** Agents, Tools, Changes, Tasks, Side chat, Downloads, This PC and Bridge use the data on their boards.
  - **Memory graph:** `buildMemoryGraph(7, 320)`, with the Memory board's named nodes (Nate, "LF line endings; check git diff --stat", …) and their why-trail.
- `play()` emits a timed script, 1 event every 2.5 s at `speed: 1`:
  - Mission step ticks.
  - A `memory.recalled` event.
  - A task tail line.
  - Download progress for `qwen2.5-coder:7b`.
  - After the ask is answered, a new alpha turn: "Installed. Benchmarking the buffer…"

- [ ] **Step 1: Write the failing tests** `mock/backend.test.ts`:

```ts
test("session.list has the board's sessions and proposal", async () => {
  const b = createMockBackend(); const r: any = await b.handle("session.list", {});
  expect(r.sessions.map((s: any) => s.title)).toContain("CSV importer: quoted newlines");
  expect(r.proposals[0].title).toBe("Prune 6 stale worktrees");
});
test("answering the ask once records it and is idempotent", async () => {
  const b = createMockBackend(); const ev: AppEvent[] = []; b.onEvent(e => ev.push(e));
  const s: any = await b.handle("session.get", { id: "csv" }); const ask = s.turns.find((t: any) => t.kind === "ask");
  await b.handle("permission.answer", { sessionId: "csv", askId: ask.askId, choice: "once" });
  await b.handle("permission.answer", { sessionId: "csv", askId: ask.askId, choice: "deny" });
  const again: any = await b.handle("session.get", { id: "csv" });
  expect(again.turns.find((t: any) => t.kind === "ask").answered).toBe("once");
  expect(ev.filter(e => e.type === "turn").length).toBe(1);
});
test("overrule writes a constraint", async () => { /* decision.overrule -> returned entry.kind === "constraint", by === "Nate"; record grows by 1 */ });
test("unknown method is -32601", async () => { await expect(createMockBackend().handle("nope", {})).rejects.toMatchObject({ code: -32601 }); });
test("memory graph is deterministic and sized", () => {
  const a = buildMemoryGraph(7, 320), b = buildMemoryGraph(7, 320);
  expect(a.nodes.length).toBe(320); expect(a).toEqual(b);
  expect(new Set(a.nodes.map(n => n.source))).toEqual(new Set(["lived","told","read","inferred"]));
});
test("memory transport round-trips through RpcClient", async () => { /* new RpcClient(createMemoryTransport(createMockBackend())).call("cortex.list",{}) resolves to array with qwen2.5-coder:7b */ });
```

- [ ] **Step 2: Run them and confirm they fail.**

- [ ] **Step 3: Implement `mock/*`.**
  - State lives in one object per backend instance. There are no module-level globals, so tests stay isolated.

- [ ] **Step 4: Verify.**
  - The tests pass.
  - `npm run mock` prints the ws line.
  - `npx wscat -c ws://127.0.0.1:7841`, sending a `session.list` frame, returns the sessions.

- [ ] **Step 5: Commit.** `feat(desktop): mock backend playing the approved boards' job`

---

### Task 4: The store and the app shell (rail, sidebar, top bar, routes)

**Files:**
- Create: `src/store/sessions.ts`, `src/store/ui.ts`, `src/shell/AppFrame.tsx`, `src/shell/Rail.tsx`, `src/shell/Sidebar.tsx`, `src/shell/TopBar.tsx`, `src/shell/Banner.tsx`, `src/overlays/Confirm.tsx`, `src/test/harness.tsx`.
- Modify: `src/App.tsx`.
- Test: `src/shell/shell.test.tsx`.

**Interfaces:**
- Consumes: `useBackend`, `useConnection`, `AppEvent`, `createMemoryTransport` (tests only).
- Produces:
  - `useSessions` (zustand): `{ list: SessionSummary[]; proposals: Proposal[]; open: Record<string, Session>; recalled: Record<string, string[]>; load(c: RpcClient): Promise<void>; openSession(c, id): Promise<void>; apply(e: AppEvent): void }`.
  - `useUi` (zustand): `{ route: Route; dock: PaneId[]; activePane: PaneId; split: PaneId | null; settingsTab: SettingsTab | null; overlay: "screenshot"|"cortex"|null; go(r: Route): void }`.
    - `Route = {view:"session"; id} | {view:"new"} | {view:"agents"|"memory"|"tools"; sessionId}`
    - `PaneId = "terminal"|"changes"|"browser"|"files"|"tasks"|"sidechat"`
    - `SettingsTab = "code"|"notifications"|"capabilities"|"alpha"|"customize"|"appearance"`
  - `<AppFrame>` lays out `.g-session` (76px 248px 1fr) for session/new routes and `.g-canvas` (76px 1fr 380px) for canvases.
  - The rail's tiles, in this order: Code, Agents, Memory, Tools, This PC, Bridge, then the avatar `N`. Use classes `.rail .logo .rt .pip .rdiv .rbtn .me` from the Main board. This PC and Bridge open bubble panels (Task 12). The avatar opens Settings.
  - The sidebar:
    - Search with Ctrl K.
    - Sections: Pinned, Today, This week, then "Alpha suggests" (proposals, with Accept/Dismiss).
    - A `.dot` status per session.
    - The project switcher at the bottom: `.proj`, "Alpha_Project · This PC · Legion".
    - Row context menu: Rename, Pin/Unpin, Fork, Archive, Delete. Delete goes through `Confirm`.
  - The top bar: crumb (title + branch), mode pill, cortex pill, spend pill, Pause.
  - `<Banner>`: shown while `useConnection()==="closed"`, text "Alpha Code isn't running. Retrying…".
  - `<Confirm title body confirmLabel danger? onConfirm onCancel>`: the one confirm dialog, built on the `.modal` classes. Every later task reuses it.
  - `src/test/harness.tsx`:
    - `TestApp`: `<App>` over `createMemoryTransport(createMockBackend())`. It exposes `transport.setState`.
    - `spyOnCall(method): MockInstance`: spies on `RpcClient.call` for that method.
    - `openSession(id): Promise<void>`: renders and opens the session.

- [ ] **Step 1: Write the failing tests** `src/shell/shell.test.tsx`. Render `<App>` with a `BackendProvider` over `createMemoryTransport(createMockBackend())`. Importing `mock/` from a test file under `src/` is allowed; the no-mock-imports test skips `*.test.*`.

```ts
test("sidebar groups sessions like the board", async () => {
  render(<TestApp />);
  const pinned = await screen.findByRole("region", { name: "Pinned" });
  expect(within(pinned).getByText("CSV importer: quoted newlines")).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Alpha suggests" })).toHaveTextContent("Prune 6 stale worktrees");
});
test("Ctrl K focuses search and filters", async () => { /* keyboard ctrl+k -> search focused; type "httpx" -> only that row */ });
test("rail switches to Agents route", async () => { /* click "Agents" -> useUi.getState().route.view === "agents" */ });
test("banner shows when disconnected", async () => { /* transport.setState("closed") -> "Alpha Code isn't running. Retrying…" visible */ });
test("delete asks first", async () => { /* context menu Delete -> confirm dialog; Cancel -> session.delete never called */ });
```

  - Update `no-mock-imports.test.ts` to skip `*.test.*`, and add an assertion that it still catches a non-test import.

- [ ] **Step 2: Run them and confirm they fail.**

- [ ] **Step 3: Implement the store, the shell, and `App` routing.**
  - Routing is in the store, not react-router: the app has no URLs.
  - `App` builds the client from `env.ALPHA_CODE_URL`. When `location.search` has `mock=inproc` and `import.meta.env.DEV`, it uses an in-process mock instead. That import is dynamic and sits in `src/dev/inproc.ts`, which is the one allowed exception, so list it in the test's allow-list.

- [ ] **Step 4: Run the tests, then do the visual check.** The sidebar and rail are shown against `design/boards/Main.dc.html`.

- [ ] **Step 5: Commit.** `feat(desktop): app shell, sessions sidebar and connection banner`

---

### Task 5: The session view (Mission bar, job record, conversation, composer)

**Files:**
- Create: `src/session/SessionView.tsx`, `MissionBar.tsx`, `JobRecord.tsx`, `Conversation.tsx`, `TurnTool.tsx`, `TurnDecision.tsx`, `TurnAsk.tsx`, `Composer.tsx`, `answer.ts`.
- Test: `src/session/session.test.tsx`.

**Interfaces:**
- Consumes: `useSessions`, `useUi`, `Methods` (`session.*`, `permission.answer`, `decision.*`).
- Produces:
  - `<SessionView id>`: mission, then the conversation, then the composer, with `<Dock>` on the right. The dock is a stub until Task 7.
  - `answerAsk(c: RpcClient, sessionId: string, askId: string, choice: PermissionChoice): Promise<void>` in `src/session/answer.ts`:
    - It keeps a module-level in-flight/answered `Set<askId>`, so a second call for the same `askId` resolves without sending.
    - The ask card uses it, and so does the notification in Task 13.
  - Every turn has a hover menu with "Fork from here", which calls `session.fork({id, fromTurnId})` and opens the new session.
  - The Mission bar (`.mission .goal .crit .steps .meta .now`):
    - Its content is laid out like the board.
    - Clicking it opens `<JobRecord>`, a drawer listing `session.record` grouped by kind, with a status tag per entry.
  - Tool card (`.tool`):
    - Shows tool, target, ms, and "Expected" / "Got".
    - When `surprise` is set: the `.surprise` style, the "Surprise" label and the `Replanned` line.
  - Decision chip (`.decision`):
    - Pin calls `decision.pin`.
    - Overrule opens an inline field, "Make this a constraint", and calls `decision.overrule`.
  - Ask (`.ask`):
    - Buttons: "Allow once", "Always allow <prefix>", "Deny"; Esc denies.
    - "Always" goes through `<Confirm>` first.
    - It answers through `answerAsk`, so a double click sends once. Once `answered` is set, it shows the answer.
  - Composer (`.cwrap .composer`):
    - A textarea; Enter sends and Shift+Enter makes a newline.
    - Mode segmented control: Plan / Ask first / Accept edits.
    - Cortex pill: opens the CortexModal (Task 14).
    - Attach (Tauri dialog), Screenshot (opens overlay, Task 13), Folder (This PC list).

- [ ] **Step 1: Write the failing tests** `src/session/session.test.tsx`, against the in-process mock:

```ts
test("mission bar shows objective, criteria and plan", async () => {
  await openSession("csv");
  expect(screen.getByText("Make the CSV importer accept quoted newlines without breaking the public API")).toBeInTheDocument();
  expect(screen.getByText("pytest tests/api").closest(".chip")).toHaveClass("bad");
  expect(screen.getByText("plan 4/7")).toBeInTheDocument();
});
test("surprise card shows expected vs got and replanned", async () => { /* text "Surprise", "2 failed: read_csv() now returns a list, not an iterator", "Replanned" */ });
test("overrule turns a decision into a constraint", async () => { /* click Overrule, type, submit -> job record drawer lists it under Constraints, by Nate */ });
test("double click on Allow once sends one answer", async () => {
  const spy = spyOnCall("permission.answer"); await openSession("csv");
  const btn = screen.getByRole("button", { name: "Allow once" }); await user.dblClick(btn);
  expect(spy).toHaveBeenCalledTimes(1);
});
test("Always allow needs a confirm", async () => { /* click Always allow uv pip -> Confirm; Cancel -> spy not called */ });
test("Esc denies the open ask", async () => { /* keyboard Escape -> permission.answer choice "deny" */ });
test("the ask survives a reconnect", async () => { /* setState closed then open -> ask buttons still shown, session.get re-called */ });
test("fork from a turn opens the new session", async () => { /* hover user turn, Fork from here -> session.fork fromTurnId; route.id is the new id */ });
test("Enter sends, Shift+Enter is a newline", async () => { /* session.send called once with text */ });
```

- [ ] **Step 2: Run them and confirm they fail.**

- [ ] **Step 3: Implement.**
  - The conversation is bottom-anchored (`.convo`, `justify-content:flex-end`) and auto-scrolls when a new turn arrives, unless the person has scrolled up.

- [ ] **Step 4: Run the tests, then do the visual check** against `Main.dc.html` and `MainPaper.dc.html` (theme `paper`).

- [ ] **Step 5: Commit.** `feat(desktop): session view with Mission bar, tool cards, decisions and asks`

---

### Task 6: New session screen

**Files:**
- Create: `src/newsession/NewSession.tsx`.
- Test: `src/newsession/newsession.test.tsx`.

**Interfaces:**
- Consumes: `session.create`, `cortex.list`, `useSessions` (recent), `useUi.go`.
- Produces: the `{view:"new"}` route, matching `Empty.dc.html`:
  - The hero (`.hero .hero-l .orb-wrap .orb-glow .orb .orbit .sat`) with the serif heading.
  - The composer (reuses `Composer` in `variant="new"`).
  - Project cards (`.pcard`) and recent cards (`.rcard`).
  - Submitting calls `session.create` with the chosen project, cortex and mode, then goes to the new session.
  - The orb animation respects `data-motion="reduced"` (static).

- [ ] **Step 1: Write the failing tests.**
  - `"create sends objective, project, cortex and mode and opens the session"`.
  - `"empty objective keeps Start disabled"`.
  - `"reduced motion renders no orbit animation"`: `.orbit` has a computed `animation-name` of `none` when `data-motion="reduced"`. Add `[data-motion=reduced] .orbit,[data-motion=reduced] .orb-glow{animation:none}` to `ac.css`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests, then do the visual check** against `Empty.dc.html` and `EmptyTide.dc.html`.
- [ ] **Step 5: Commit.** `feat(desktop): new session screen`

---

### Task 7: The pane dock, Changes, Tasks and Side chat

**Files:**
- Create: `src/panes/Dock.tsx`, `ChangesPane.tsx`, `TasksPane.tsx`, `SideChatPane.tsx`, `src/native/windows.ts`.
- Test: `src/panes/panes.test.tsx`.

**Interfaces:**
- Consumes: `useUi` (`dock`, `activePane`, `split`), `changes.*`, `tasks.*`, `sidechat.*`, `<Confirm>`.
- Produces:
  - `<Dock sessionId>`: `.dock .dock-tabs .dock-sub .dock-foot`, with tabs in the board order: Terminal, Changes, Browser, Files, Tasks, Side chat.
    - Right-click a tab: "Split" or "Open in its own window".
  - `openPaneWindow(pane: PaneId, sessionId: string): Promise<void>` in `src/native/windows.ts`.
    - It creates a `WebviewWindow` with label `pane-<pane>-<sessionId>`, url `/?pane=<pane>&session=<id>`, 720×800, frameless.
    - `App` renders just that pane when `?pane=` is set.
    - Browser fallback: `window.open` with the same URL.
  - `<ChangesPane>` (`Changes.dc.html`):
    - A file list with M/A/D and +/−.
    - The diff (`.diff`) in unified or split mode (a segmented control), with Accept and Revert per hunk.
    - The footer: commit message field, then Commit. Push and Open PR go through `<Confirm>`; the PR confirm has a "Draft" switch.
    - The PR's CI status tag; "Put on the ground" (`changes.land`) also goes through `<Confirm>`.
  - `<TasksPane>` (`Tasks.dc.html`): one row per `BgTask`, with status dot, kind, live tail (last 200 lines), Stop, and a "Keep awake while this runs" switch.
  - `<SideChatPane>` (`SideChat.dc.html`):
    - A separate thread.
    - "Send to session" on any Alpha reply calls `sidechat.toSession`. Nothing else changes the job.

- [ ] **Step 1: Write the failing tests.**
  - `"dock tabs follow the board order"`.
  - `"split shows two panes"`.
  - `"revert hunk calls changes.hunk with action revert and marks it"`.
  - `"push needs confirm"`: Cancel means `changes.push` is never called.
  - `"PR confirm sends draft flag"`.
  - `"task tail keeps the last 200 lines"`: feed 500 `task` events, and 200 `.term` lines are rendered.
  - `"side chat never calls session.send"`.
  - `"?pane=changes renders only the Changes pane"`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.** Diff rendering uses the backend's hunks as given. `diff` (jsdiff) is used only for split view line pairing.
- [ ] **Step 4: Run the tests, then do the visual check** against `Changes.dc.html`, `Tasks.dc.html` and `SideChat.dc.html`.
- [ ] **Step 5: Commit.** `feat(desktop): pane dock with Changes, Tasks and Side chat`

---

### Task 8: This PC folders (the access gate) and the Files pane

**Files:**
- Create: `src-tauri/src/folders.rs` (adapted from Reclip `local_files.rs`), `src-tauri/src/fs.rs`, `src/native/folders.ts`, `src/native/fs.ts`, `src/panes/FilesPane.tsx`.
- Test: Rust tests in `folders.rs` and `fs.rs`; `src/panes/files.test.tsx`.

**Interfaces:**
- Produces (Rust):
  - `enum Access { Read, Edit, Run }`, ordered `Read < Edit < Run`.
  - `struct Folder { path: String, access: Access, pinned: bool }`, persisted to the app config dir as `folders.json`.
  - `pub fn check_inside(app: &AppHandle, path: &str, need: Access) -> Result<PathBuf, String>`.
    - It canonicalises (`dunce::canonicalize`) and refuses UNC paths.
    - It compares case-insensitively on Windows.
    - It requires a folder whose canonical path is a prefix and whose `access >= need`.
    - Otherwise it returns `Err("outside allowed folders")`.
    - If the path does not exist, it checks the nearest existing parent.
  - Commands:
    - `folders_list() -> Vec<Folder>`
    - `folders_add(path, access)`: picks through the dialog if `path` is empty.
    - `folders_set_access(path, access)`
    - `folders_remove(path)`
    - `folders_pin(path, pinned)`
  - `fs_tree(root: String, depth: u8) -> Result<Vec<Entry>, String>`, where `Entry { path, name, dir: bool, size: u64 }`.
    - It skips `.git`, `node_modules`, `target` and `.venv`.
    - It stops at 5,000 entries and adds a `{name:"…", dir:false}` marker.
  - `fs_read(path: String, max: u64) -> Result<FileView, String>`, where `FileView { text: Option<String>, size: u64, binary: bool, too_large: bool }`.
  - `fs_reveal(path)`.
- Produces (TS):
  - The wrappers.
  - `<FilesPane sessionId>` (`Files.dc.html`):
    - A tree of the worktree, with changed files marked (from `changes.list`).
    - Quick open (Ctrl P, fuzzy by name).
    - A read-only viewer with `highlight.js` by extension.
    - Over `env.FILE_VIEW_MAX_BYTES` it shows "Too large to show here" with Reveal.
    - Binary files show "Binary file".

- [ ] **Step 1: Write the failing Rust tests:**

```rust
#[test] fn inside_allowed_ok() {}
#[test] fn dotdot_escape_refused() { /* allowed/a/../../x -> Err */ }
#[test] fn other_drive_refused() {}
#[test] fn unc_refused() { /* \\\\server\\share\\x */ }
#[test] fn junction_out_refused() { /* mklink /J inside -> outside; read through it -> Err */ }
#[test] fn case_variant_ok_on_windows() {}
#[test] fn access_level_enforced() { /* Read folder, need Run -> Err */ }
#[test] fn tree_skips_heavy_dirs_and_caps() {}
#[test] fn read_flags_too_large_and_binary() {}
```

  - TS tests: `"changed files are marked"`, `"quick open filters by name"` and `"too large shows Reveal"`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.**
  - `folders_add` with `Run` access is only ever called from a UI path that went through `<Confirm>` ("Alpha may run programs in <path>").
  - Add `dunce` to Cargo.
- [ ] **Step 4: Run the tests, then do the visual check** against `Files.dc.html`.
- [ ] **Step 5: Commit.** `feat(desktop): This PC folder gate and Files pane`

---

### Task 9: Terminal pane (ConPTY + xterm.js)

**Files:**
- Create: `src-tauri/src/pty.rs`, `src/native/pty.ts`, `src/panes/TerminalPane.tsx`.
- Modify: `src-tauri/Cargo.toml` (`portable-pty`; pin the version that installs, 0.9.x at time of writing), `src-tauri/src/lib.rs` (register the commands and state).
- Test: Rust tests in `pty.rs`; `src/panes/terminal.test.tsx`.

**Interfaces:**
- Consumes:
  - `folders::check_inside(app, path, Access::Run) -> Result<PathBuf, String>` (Task 8).
  - `AppEvent` `terminal.command`.
- Produces (Rust):
  - `#[tauri::command] pty_open(app, state: State<Ptys>, cwd: String, shell: String, cols: u16, rows: u16) -> Result<String, String>`.
    - `shell` is `"powershell"` (`powershell.exe -NoLogo`) or `"gitbash"` (`C:\Program Files\Git\bin\bash.exe --login -i`, if it exists; else `Err("Git Bash not found")`).
    - Output is emitted as event `pty://<id>` with `{data: String}` (UTF-8, lossy). On exit it emits `pty-exit://<id>` with `{code: i32}`.
  - `pty_write(id, data: String)`, `pty_resize(id, cols, rows)` and `pty_close(id)`, each returning `Result<(), String>`.
- Produces (TS):
  - `openPty(opts): Promise<PtyHandle>`, with `PtyHandle { id; write(s); resize(c, r); close(); onData(cb); onExit(cb) }`.
  - Browser fallback: rejects with `"desktop app only"`.
  - `<TerminalPane sessionId>`:
    - Shell tabs, "+", and PowerShell or Git Bash.
    - xterm with fit addon and theme colours from `--term`. Scrollback is `env.TERM_SCROLLBACK`.
    - The cwd is the session's `worktree`.
    - On `terminal.command`, it writes a dim banner line, `\x1b[2m▸ Alpha ran: <command>\x1b[0m`, so Alpha's commands show in the same terminal. Typing works as normal.

- [ ] **Step 1: Write the failing Rust tests** (`cargo test pty`):

```rust
#[test] fn opens_powershell_in_allowed_dir_and_echoes() { /* allow tempdir; open; write "echo hi\r\n"; read until "hi" within 10 s */ }
#[test] fn refuses_cwd_outside_allowed() { /* cwd = C:\Windows -> Err contains "outside allowed folders" */ }
#[test] fn close_kills_child() { /* open, close, child.try_wait() is Some within 2 s */ }
```

  - TS tests (`terminal.test.tsx`, with `@xterm/xterm` mocked): `"Alpha's command is written as a banner"` and `"browser fallback shows desktop app only"`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement `pty.rs`.**
  - It is a reader thread per PTY that emits events.
  - State is `Ptys(Mutex<HashMap<String, PtyEntry>>)`.
  - Every PTY is closed on window `Destroyed`.
  - Then implement `pty.ts` and `TerminalPane`.
- [ ] **Step 4: Verify.**
  - The tests pass.
  - In `npm run tauri dev`, the Terminal pane opens PowerShell in the worktree, and `Get-Location` prints it.
  - Pasting 50,000 lines keeps the UI responsive.
- [ ] **Step 5: Commit.** `feat(desktop): terminal pane on ConPTY with Alpha's commands inline`

---

### Task 10: Browser pane (child webview)

**Files:**
- Create: `src-tauri/src/browser.rs`, `src/native/browser.ts`, `src/panes/BrowserPane.tsx`.
- Test: Rust tests for `site_allowed`; `src/panes/browser.test.tsx`.

**Interfaces:**
- Consumes: settings `code.allowedSites: string[]` and `code.keepCookies: "session"|"shared"` (`settings.get`).
- Produces (Rust):
  - `pub fn site_allowed(url: &str, allowed: &[String]) -> bool`.
    - It matches host or `*.host`.
    - `localhost`, `127.0.0.1` and `[::1]` are always allowed.
    - Only `http`/`https` schemes are allowed.
  - `browser_open(app, session: String, url: String, x: f64, y: f64, w: f64, h: f64, allowed: Vec<String>) -> Result<(), String>`.
    - It adds a child webview labelled `browser-<session>` to `main` (Tauri `unstable` `Window::add_child`).
    - Its data directory is per session (`<app_data>/browser/<session>`), or shared (`<app_data>/browser/shared`) by setting.
  - `browser_navigate(session, url)`, `browser_bounds(session, x, y, w, h)`, `browser_hide(session)` and `browser_close(session)`.
  - Navigation to a site that is not allowed is cancelled (`on_navigation` returns false) and emits `browser-blocked://<session>` `{url}`.
- Produces (TS):
  - `<BrowserPane sessionId>` (`Browser.dc.html`): address bar, back/forward/reload, and the "Alpha is using this page" strip when the mock says so.
  - The pane measures its rect (ResizeObserver) and calls `browser_bounds`.
  - A blocked site shows "Not on the allowed sites list" with "Allow this site". That goes through `<Confirm>`, then `settings.set`.
  - Browser fallback: an `<iframe>` for localhost only, else "desktop app only".

- [ ] **Step 1: Write the failing tests:**
  - Rust `site_allowed`: allowed host, a subdomain under `*.host`, a lookalike `evilgithub.com` refused, `file://` refused, localhost ok.
  - TS: `"blocked event shows allow prompt"` and `"bounds follow pane resize"`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.**
  - When the dock switches away from Browser, call `browser_hide`.
  - Overlays (settings, confirm, screenshot) hide it too, so the webview never covers a modal.
- [ ] **Step 4: Verify.**
  - The tests pass.
  - In `tauri dev`, opening `http://localhost:1430` and github.com works.
  - A site that is not allowed is blocked.
  - The visual check against `Browser.dc.html`.
- [ ] **Step 5: Commit.** `feat(desktop): built-in browser pane with allowed sites`

---

### Task 11: The three canvases (Agents, Tools, Memory)

**Files:**
- Create: `src/canvases/CanvasFrame.tsx`, `AgentsCanvas.tsx`, `ToolsCanvas.tsx`, `MemoryCanvas.tsx`, `src/canvases/layout.ts`.
- Test: `src/canvases/canvases.test.tsx`, `src/canvases/layout.test.ts`.

**Interfaces:**
- Consumes: `agents.*`, `tools.*`, `memory.*`, and the `memory.recalled` events (`useSessions.recalled`).
- Produces:
  - `<CanvasFrame title tabs inspector>`: the `.g-canvas` layout with the canvas top bar (`.top`), segmented tabs (`.seg`), the legend (`.legend`) and the right inspector (`.insp`).
  - `<AgentsCanvas sessionId>` (`Agents.dc.html`):
    - xyflow, with nodes as `.node` cards (`run`/`wait`/`alpha`/`rest`).
    - Edges: spawned-by. Shared entries are `.entry` nodes (`unv`/`conf`), with written-by and read-by edges.
    - Tabs: The team / One agent / Resting ground.
    - The inspector: the selected agent's tools, budget and track, with Watch its steps / Switch cortex / Stop. Stop goes through `<Confirm>`.
    - Resting ground: parked agents with "Keeps:" and a Wake button (`agents.wake`).
  - `<ToolsCanvas>` (`Tools.dc.html`):
    - Tabs: Toolbox / Forge / Usage.
    - Toolbox: three `.zone`s (Built in, Forged by Alpha, Plugins and connectors).
    - Forge: the lifecycle row proposed → tested → judged → registered → in use → retired, with the trial tool's review. Approve/Reject call `tools.review`; Approve goes through `<Confirm>` and shows its permissions.
    - The inspector: versions, "When it surprised Alpha", and history: "Created in <createdBy>", then "Helped: <helped>".
  - `<MemoryCanvas sessionId>` (`Memory.dc.html`):
    - A `sigma` WebGL renderer over a `graphology` graph built from `MemGraph`.
    - Node colour by source: `--told`, `--read`, lived = `--acc`, inferred = `--text-3`. Size by strength; stale nodes are dimmed.
    - Recalled nodes pulse (sigma node reducer + `requestAnimationFrame`) while `recalled[sessionId]` holds them.
    - Tabs: Graph / Timeline / Procedures.
    - Filters: kind, source, project, search.
    - Time scrub: a range over `born` dates. It calls `memory.graph({at})`, debounced 200 ms.
    - The inspector: confidence, "Why Alpha believes this" (`memory.why`), "Changed over time", and Correct it / Merge with… / Forget it.
      - Merge picks a second node by search and calls `memory.merge`.
      - Forget goes through `<Confirm>`.
  - `layoutForceAtlas(g: Graph, iterations = 200): void` in `layout.ts` (`graphology-layout-forceatlas2`). Positions are seeded from node id hashes, so the layout is the same on every open.

- [ ] **Step 1: Write the failing tests.** Sigma is mocked in jsdom, because it needs WebGL; the layout and the reducers are pure and tested directly.
  - `"agents canvas draws the team and unverified entry"`: `"Investigator"` and an `.entry.unv` with text "read_csv() is iterated lazily in 3 places".
  - `"wake calls agents.wake for a resting agent"`.
  - `"forge shows lifecycle with current stage"`: `bench_large_file` is at "tested", showing 2/3.
  - `"approve tool needs confirm"`.
  - `"memory filters by source"`: unchecking "inferred" removes every inferred node from the graph passed to sigma.
  - `"forget needs confirm and removes the node"`.
  - `"why trail lists three steps for the LF node"`.
  - `"layout is deterministic"`: the same graph gives the same positions.
  - `"5,000-node graph builds and lays out under 3 s"`: `buildMemoryGraph(1, 5000)`, layout with `iterations=50`, then `expect(elapsed).toBeLessThan(3000)`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.** The xyflow node types are registered once per canvas. Node positions come from the board, with a `layout.ts` grid fallback for more nodes.
- [ ] **Step 4: Run the tests, then do the visual check** of each canvas against its board.
- [ ] **Step 5: Commit.** `feat(desktop): Agents, Tools and Memory canvases`

---

### Task 12: The bubble, its panels, and the Bridge on this computer

**Files:**
- Create:
  - Bubble UI: `src/bubble/TopLayer.tsx`, `PanelFrame.tsx`, `WindowBubble.tsx` (copied from Reclip `src/components/desktop/`, then adapted), `ThisPcPanel.tsx`, `DownloadsPanel.tsx`, `BridgePanel.tsx`, `TasksPanel.tsx`.
  - Rust: `src-tauri/src/hw.rs` (from Reclip `render/hw.rs`, keeping `Cpu`, `Gpu` and RAM/disk and dropping encoders), `awake.rs` (copied as is), `downloads.rs` (from Reclip).
  - Native wrappers: `src/native/{hw,awake,downloads}.ts`.
- Test: Rust tests in `hw.rs` (`fits`) and `downloads.rs`; `src/bubble/bubble.test.tsx`.

**Interfaces:**
- Produces (Rust):
  - `bridge_hardware(rescan: bool) -> Hardware`, where `Hardware { cpu, gpus: Vec<Gpu{name, vram_mb}>, ram_mb, disks: Vec<{mount, free_mb}> }`.
  - `pub fn fits(vram_mb: u64, model_gb: f64) -> bool`: true when `model_gb*1024*1.2 <= vram_mb` (20% headroom).
  - `bridge_keep_awake(on: bool, on_battery: bool)`.
    - It holds an `Awake` in state, and is released when `on=false`.
    - When `on_battery=false` and the PC is on battery, it releases and emits `awake://released`.
  - `download_start(id, url, name)`, `download_cancel`, `download_reveal` and `download_open`, as in Reclip. Progress goes to `download://<id>`.
  - **The UI calls `download_start` only after `downloads.answer {allow:true}`.**
- Produces (TS):
  - `<WindowBubble>`:
    - Reclip's drag, edge-settle and fan-out: move, minimise, maximise, close.
    - Plus the four panel fans: This PC, Downloads, Bridge, Tasks.
    - Size and edge come from `Appearance`. The store key is `alpha-code-window-bubble`.
  - The ring state comes from the open sessions:
    - `ringState(sessions: SessionSummary[], missions: Record<string, Mission>): {kind: "working"; progress: number} | {kind: "waiting"} | {kind: "done"} | {kind: "error"} | {kind: "idle"}`.
    - Priority: waiting > error > working > done > idle.
    - `progress = plan.current / plan.steps.length` of the running session.
    - The waiting badge shows the count of waiting sessions.
  - The panels match `Bubble.dc.html`:
    - **This PC:** folders with access (`folders_*`), Open a folder, Clone, worktree size, prune stale.
    - **Downloads:** progress, "needs your yes" with Allow/Deny.
    - **Bridge:**
      - Hardware chips and the GPU memory bar.
      - The local models that fit (`fits` over `cortex.list` local entries with a size).
      - Keep this PC awake (wired to `bridge_keep_awake`).
      - Screenshots (asks each time).
      - "Change system settings: never; Alpha tells you how", as a lock icon with no control.
    - **Tasks:** running/waiting, with Answer jumping to the session.
  - The rail's This PC and Bridge tiles open the same panels.

- [ ] **Step 1: Write the failing tests:**
  - Rust: `fits(8192, 4.7)` is true, `fits(4096, 4.7)` is false, `fits(8192, 7.0)` is false.
  - Rust: `download_cancel` of an unknown id is a no-op.
  - TS: `"ring is waiting when any session waits, with count badge"` and `"ring progress is plan.current/steps"`.
  - TS: `"download starts only after Allow"`: `download_start` is mocked; it is not called before the click and called once after.
  - TS: `"Run access asks first"`: setting a folder to Run opens `<Confirm>`.
  - TS: `"system settings row has no switch"`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.** Remove from the copied components all Aretlyx-specific imports (Logo, transfers, mobile shell). The logo is the `.logo` α mark.
- [ ] **Step 4: Verify.**
  - The tests pass.
  - In `tauri dev`, the bubble moves the window, the four panels open, the Bridge shows the RTX 4060 with 8 GB, and keep-awake holds (`powercfg /requests` lists the app).
  - The visual check against `Bubble.dc.html`.
- [ ] **Step 5: Commit.** `feat(desktop): bubble with This PC, Downloads, Bridge and Tasks`

---

### Task 13: Screenshot overlay and notifications

**Files:**
- Create: `src-tauri/src/shot.rs`, `src-tauri/src/notify.rs`, `src/native/shot.ts`, `src/native/notify.ts`, `src/overlays/ScreenshotOverlay.tsx`.
- Modify: Cargo (`xcap`, pin what installs; `tauri-plugin-notification = "2"`), capabilities (`notification:default`).
- Test: Rust `shot.rs` test (`crop`); `src/overlays/screenshot.test.tsx`; `src/native/notify.test.ts`.

**Interfaces:**
- Produces (Rust):
  - `shot_targets() -> Vec<Target{kind:"screen"|"window", id: u32, title: String}>`.
  - `shot_capture(kind: String, id: u32, rect: Option<[u32;4]>) -> Result<String, String>`.
    - It hides the main window, captures, then shows the window again.
    - It saves a PNG to `<app_cache>/shots/<ts>.png` and returns the path.
  - `pub fn crop(img: &RgbaImage, rect: [u32;4]) -> RgbaImage`, clamped to the image bounds.
  - `notify_send(title, body, ask_id: Option<String>)`: an OS notification. When the window is not focused it also calls `request_user_attention(Critical)` (taskbar flash).
- Produces (TS):
  - `<ScreenshotOverlay>` (`Screenshot.dc.html`):
    - Choose Screen / Window / Region.
    - Region selection draws over a frozen capture.
    - Annotate with pen, box and arrow on a canvas.
    - "Attach" adds the path to the composer's attachments.
    - When the backend asks for one (a `notify` event with a screenshot hint), the overlay opens with "Alpha asked for a screenshot" and Cancel.
  - `useNotifications()`: subscribes to `notify` events, and calls `notify_send` when the window is unfocused and the matching Notifications setting is on.
    - Clicking a notification focuses the window and opens its session.
    - An ask notification's "Allow" calls `answerAsk` (Task 5), the same function the in-app card uses. A second answer for the same `askId` is dropped.

- [ ] **Step 1: Write the failing tests:**
  - Rust: `crop` clamps a rect larger than the image.
  - TS: `"attach adds the path to the composer"`.
  - TS: `"notification only when unfocused and setting on"`.
  - TS: `"notification answer plus in-app answer sends once"`: call `answerAsk` twice concurrently, and `permission.answer` is called once.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Verify.**
  - The tests pass.
  - In `tauri dev`: a region shot attaches, and a minimised window gets a notification and a taskbar flash on the mock's ask.
  - The visual check against `Screenshot.dc.html`.
- [ ] **Step 5: Commit.** `feat(desktop): screenshots and OS notifications`

---

### Task 14: Switch cortex

**Files:**
- Create: `src/overlays/CortexModal.tsx`.
- Test: `src/overlays/cortex.test.tsx`.

**Interfaces:**
- Consumes: `cortex.list`, `cortex.switch`, `bridge_hardware` + `fits` (Task 12; through `src/native/hw.ts`, which exports `fitsLocal(vramMb, sizeGb)` mirroring the Rust rule).
- Produces: the `Cortex.dc.html` modal.
  - Groups: Local (Ollama), This network (remote llama-server), Frontier (shown as "at deployment" and disabled unless the backend marks it available).
  - Each row shows the fits-this-GPU tag and the cost.
  - The line under the list: "Mission, memory and tools stay the same."
  - Switching calls `cortex.switch` and closes. The top bar pill updates from the `mission` event, not optimistically.

- [ ] **Step 1: Write the failing tests:**
  - `"frontier rows are disabled at this stage"`.
  - `"switch calls cortex.switch and pill updates on mission event"`.
  - `"model that does not fit is tagged"`.
- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests, then do the visual check.**
- [ ] **Step 5: Commit.** `feat(desktop): switch cortex mid-session`

---

### Task 15: Settings overlay (six tabs) and Appearance

**Files:**
- Create: `src/settings/schema.ts`, `src/settings/SettingsModal.tsx`, `src/settings/tabs/{Code,Notifications,Capabilities,YourAlpha,Customize,Appearance}.tsx`, `src/store/settings.ts`.
- Test: `src/settings/settings.test.tsx`.

**Interfaces:**
- Consumes: `settings.get/set`, `identity.get`, `connectors.*`, `memory.export`, `folders_*`, theme (Task 1), `<Confirm>`.
- Produces:
  - **`schema.ts`:** `SETTINGS: SettingDef[]`, where `SettingDef { key; tab: SettingsTab; section; label; hint?; type: "switch"|"select"|"text"|"list"|"seg"; options?: string[]; later?: boolean; widens?: boolean }`.
    - It holds every row of the six Settings boards, in their order and copy.
    - `widens: true` on:
      - `code.allowBypass`
      - `capabilities.computerUse`
      - `capabilities.internetInFiles`
      - `capabilities.downloadSites`
      - `code.allowedSites`
      - `code.prAuto`
    - `later: true` rows (Remote Control, Email) render disabled with a "Coming later" tag.
    - Defaults come from the backend; the branch prefix default is `alpha-code`.
  - **`useSettings`:**
    - `{ values: Settings; set(c, key, value): Promise<void>; apply(e: AppEvent): void }`.
    - `apply` ignores `settings.changed` for any `widens` key whose new value widens: `true`, or a longer list. It pushes a toast: "Alpha tried to change a permission setting; it was ignored".
    - `set` of a widening value requires `confirmed: true` (the tab passes it after `<Confirm>`).
  - **`<SettingsModal>`** (`.scrim .modal .mnav .mi .mbody .mhead .mscroll .sec .sr`):
    - The left nav has the six tabs. Esc closes it.
    - The browser webview is hidden while it is open (Task 10).
  - **The tabs** match `SettingsCode`, `SettingsNotifications`, `SettingsCapabilities`, `SettingsAlpha`, `SettingsCustomize` and `SettingsAppearance` `.dc.html`.
    - **Your Alpha:**
      - The identity block is read-only: no inputs, and the text "Alpha's own".
      - "Your memory" opens the Memory canvas with `scope:"me"`.
      - Export saves the Markdown through the dialog plugin.
      - Import opens a paste box ("Paste a memory export from another AI") and calls `memory.import`. What comes in is stored as `told`, never `lived`.
    - **Appearance:**
      - Writes `Appearance` locally (Task 1), not through the backend.
      - Theme cards preview each theme by wrapping a mini mock in `.t-<theme>`.

- [ ] **Step 1: Write the failing tests:**

```ts
test("six tabs in board order", async () => { /* Code, Notifications, Capabilities, Your Alpha, Customize, Appearance */ });
test("bypass toggle asks with the warning and Cancel leaves it off", async () => { /* settings.set not called */ });
test("backend cannot widen a permission setting", () => {
  useSettings.setState({ values: { "code.allowBypass": false } });
  useSettings.getState().apply({ type: "settings.changed", key: "code.allowBypass", value: true });
  expect(useSettings.getState().values["code.allowBypass"]).toBe(false);
  expect(screen.getByText("Alpha tried to change a permission setting; it was ignored")).toBeInTheDocument();
});
test("backend may narrow a permission setting", () => { /* true -> false applies */ });
test("identity is read-only", async () => { /* Your Alpha tab: identity block has no textbox/inputs */ });
test("coming later rows are disabled", async () => {});
test("appearance theme applies immediately and persists", async () => { /* click Tide -> html has t-tide; saveAppearance called */ });
test("every SETTINGS key appears on its tab", async () => { /* iterate SETTINGS, open its tab, getByText(label) */ });
```

- [ ] **Step 2: Run them and confirm they fail.**
- [ ] **Step 3: Implement.** Fill the mock's `settings.get` defaults for every `SETTINGS` key, in `mock/scenario.ts`.
- [ ] **Step 4: Run the tests, then do the visual check** of all six tabs against their boards.
- [ ] **Step 5: Commit.** `feat(desktop): settings overlay with six tabs and appearance`

---

### Task 16: Parity pass, build and README

**Files:**
- Modify: whatever the parity pass finds, `desktop/README.md`, root `README.md` (one line under "Two laptops" pointing to `desktop/README.md`).
- Test: `src/parity.test.tsx`.

**Interfaces:**
- Consumes: everything.
- Produces:
  - `src/parity.test.tsx`: one test per board, 21 in all.
    - Each renders the route and state that board shows: theme, pane, overlay and tab.
    - Each asserts that the board's 3 most distinctive strings are on screen. Extract them by hand from the board text.
    - Example: `Memory`: "Why Alpha believes this", "Changed over time", "Every node keeps where it came from."
  - `desktop/README.md` covers:
    - Setup on each laptop: `npm install`; Rust is needed for `tauri dev`.
    - `npm run mock`, then `npm run dev` (browser) or `npm run tauri dev` (app).
    - The contract (link to `src/contract/methods.ts`), and the env vars.
    - "Switching to the real backend: run `python -m Alpha_Code serve` and point `VITE_ALPHA_CODE_URL` at it (Plan 3)."

- [ ] **Step 1: Write the parity test** (it fails wherever a board's strings are missing).
- [ ] **Step 2: Run the tests.** `npm test`: fix each failure in the component, not the test.
- [ ] **Step 3: Visual pass.**
  - Open each of the 21 boards (`design/boards/*.dc.html`, served by the existing `design-preview` launch entry or a local http server) next to the app at 1440×900.
  - Fix spacing, colour or copy differences.
  - Check Paper (light) for invisible text, and check reduced motion.
- [ ] **Step 4: Build.**
  - `npm run typecheck && npm test && cd src-tauri && cargo test && cd .. && npm run tauri build` produces `src-tauri/target/release/bundle/nsis/Alpha Code_0.1.0_x64-setup.exe`.
  - Install it, run it against `npm run mock`, and click through every screen.
- [ ] **Step 5: Commit.** `feat(desktop): parity with the 21 approved boards; build and README`

---

## After this plan

- **Plan 1** (the runtime) runs as written.
- **Plan 3:**
  - `python -m Alpha_Code serve` implements `src/contract/methods.ts` and `events.ts` over the same WebSocket.
  - A contract test replays `mock/backend.test.ts`'s cases against the real server.
  - The app switches by changing `VITE_ALPHA_CODE_URL`.
- **Optional:** update the Design System artifact (24MutJXK2Hx7WZWRnVFZ7W) to the Ember/Aretlyx/Tide/Paper tokens.
