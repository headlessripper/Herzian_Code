# Alpha Code desktop

The Tauri 2 + React app for Alpha Code: sessions with a mission, the pane dock (Terminal, Changes, Browser, Files, Tasks, Side chat), the Agents, Memory (3D) and Tools canvases, Settings, and the floating bubble.

- Plan: `docs/superpowers/plans/2026-11-10-alpha-code-desktop-app.md`
- Spec: `docs/superpowers/specs/2026-11-05-alpha-code-desktop-ui-design.md`
- The 21 approved boards are in `design/boards/`. `src/styles/ac.css` is their stylesheet, and `src/parity.test.tsx` checks the app against each one.

## Setup (each laptop)

Run these in `desktop/`:

```bash
npm install
```

You need Node 20 or later. `npm run tauri dev` and `npm run tauri build` also need Rust (stable, via rustup) and, on Windows, the WebView2 runtime, which ships with Windows 11.

## Running it

1. Start the mock backend. It speaks the real contract over WebSocket on port 7841:

   ```bash
   npm run mock
   ```

2. Then start either the browser version or the app.

   Browser (http://localhost:1430):

   ```bash
   npm run dev
   ```

   The desktop app:

   ```bash
   npm run tauri dev
   ```

`http://localhost:1430/?mock=inproc` runs the mock inside the page, so you don't need step 1. Panes that need the desktop (Terminal, Browser, Files, screenshots, downloads, the Bridge) say so when they run in a browser.

## Checks

```bash
npm run typecheck
```

```bash
npm test
```

```bash
cd src-tauri && cargo test --lib
```

```bash
npm run tauri build
```

The last one writes the Windows installer to `src-tauri/target/release/bundle/nsis/`.

## The contract

The app talks to its backend only through JSON-RPC 2.0 over one WebSocket:

- `src/contract/methods.ts` lists every method with its params and result.
- `src/contract/events.ts` lists every event the backend pushes.
- `src/contract/types.ts` holds the shared types.

Nothing in `src/` imports the mock; a test enforces that. Every backend event goes through `applyEvent` in `src/store/events.ts`.

## Settings

Every tunable is a `VITE_ALPHA_CODE_*` value in `desktop/.env`, and its code default lives in `src/lib/env.ts`. Per-machine overrides go in `desktop/.env.local`.

| Variable | What it sets |
|---|---|
| `VITE_ALPHA_CODE_URL` | The backend's WebSocket URL |
| `VITE_ALPHA_CODE_RPC_TIMEOUT_MS`, `VITE_ALPHA_CODE_RECONNECT_MAX_MS` | RPC timeout and the longest reconnect backoff |
| `VITE_ALPHA_CODE_USER_NAME` | The name in the greeting |
| `VITE_ALPHA_CODE_FILE_VIEW_MAX_BYTES`, `VITE_ALPHA_CODE_FILE_TREE_DEPTH` | Files pane limits |
| `VITE_ALPHA_CODE_TERM_SCROLLBACK` | Terminal scrollback lines |
| `VITE_ALPHA_CODE_BUBBLE_SIZE`, `VITE_ALPHA_CODE_BUBBLE_EDGE` | The floating bubble |
| `VITE_ALPHA_CODE_TOAST_MS` | How long a toast stays up |
| `VITE_ALPHA_CODE_FOLD_*_BELOW` | Window widths below which the sidebar, dock and inspector fold on their own |
| `VITE_ALPHA_CODE_MEM3D_*` | The 3D memory graph: node size, layout cooldown, camera distance and flight time, thread opacity, how many labels show and how long they run |

Permission settings follow one rule: the backend may narrow them but never widen them. Widening one needs your confirmation in Settings.

## Switching to the real backend

Run `python -m Alpha_Code serve` and point `VITE_ALPHA_CODE_URL` at it (Plan 3). The mock's cases in `mock/backend.test.ts` become the contract test for the real server.
