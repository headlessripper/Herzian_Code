# Alpha Code desktop app: the UI (design)

**Date:** 2026-11-05
**Status:** draft for approval
**Builds on:** `2026-11-05-alpha-code-v1-design.md` (the runtime) and the Aretlyx desktop app (`Documents/Reclip`: Tauri 2, React 18, Tailwind, framer-motion, xyflow).
**Order (Nate's call):** UI first. It is designed in Claude Design, built as a working app on mock data, and only then connected to Alpha Code itself.

## 1. Why

Alpha Code is to transcend Claude Code, so it needs a home that shows what makes it different. A transcript alone won't do that. The app must show Alpha's own purpose, what it remembers about this person, the agents and tools it is running or has built, and what it has changed on this computer. Nate wants it to feel like Aretlyx but be different: the same family, as a product of its own.

What follows is a foundation. Each part should go further than Claude Code where that is cheap to do well, and §10 lists the parts nobody else has.

## 2. Goals, non-goals, anti-goals

**Goals**
1. A Tauri desktop app built from Aretlyx's shell: frameless window, the floating bubble with window controls, the panels around the bubble, and the progress ring.
2. Everything Claude Code's desktop Code tab has, adapted: sessions (fork, pin, rename, archive, status), the conversation, a PowerShell terminal, Changes with GitHub, a built-in browser, screenshots, a project file viewer, side chat, background tasks, keep-awake, notifications, and a settings overlay.
3. Three live canvases: Agents, Tools and Memory.
4. A working app on mock data first, so the UI can be judged and changed before any backend exists.
5. A UI–backend contract the real Alpha Code drops into without UI changes.

**Non-goals (this phase):** the Alpha Code runtime itself (Plan 1); Aretlyx cloud deployment and multi-tenant hosting; a phone app; cloud sessions; Remote Control from a phone.

**Anti-goals**
- A clone of Claude Code with a new logo. The Mission bar, the canvases and the memory view must be first-class, not tucked away.
- Aretlyx with the studios renamed. The studios, credits and media library are not in this app.
- A UI that lies: a mock that shows things the backend contract cannot deliver.
- Any control that lets learning or a setting widen permissions without the person's explicit choice.

## 3. What comes from Aretlyx, and what changes

| Aretlyx | Alpha Code |
|---|---|
| Frameless window (`decorations: false`); controls in the bubble (`WindowBubble.tsx`, `TopLayer.tsx`) | Kept as is: move, minimise, maximise and close fan out from the bubble, which settles on the nearest side edge. |
| Bubble progress ring (renders, downloads) | The ring shows Alpha's state: working (it fills with plan progress), waiting for you (pulse), done (one flash), error. |
| **This computer** (`LocalFilesPanel`, `local_files.rs`: picked files the editor may use) | **This PC**: the folders and drives Alpha Code may work in, each with its access (read / edit / run), recent projects, and "open a project". Access is granted here and nowhere else, as in Claude Code's working folders. |
| **Download manager** (`DownloadManager`, `downloads.rs`) | **Downloads**: everything Alpha fetches (local models for Ollama, tools, packages, files from the web), each waiting for your yes, with size, source and progress, and reveal / open / cancel. |
| **Render** (`RenderPanel`, `render/`: hardware scan, encoders, keep-awake, a WebSocket bridge that runs checked commands on this computer) | **Bridge**: the link that lets Alpha Code act on this computer. It shows the hardware scan (CPU, RAM, GPUs and VRAM, disks), which local models fit, keep-awake (on battery or not), whether the bridge is connected, and the commands running now. The runner's idea (only checked work, only inside allowed folders) carries over to shell and file work. |
| (none) | **Tasks**: background tasks Alpha Code started (dev servers, long tests, watchers, subagents), with view, stop and logs. |
| Edix canvas (`CanvasPage.tsx`, xyflow) | The three canvases (§7). |
| Settings page | A settings overlay with six tabs (§8). |
| Theme: dark ink surfaces, Instrument Sans / Instrument Serif / JetBrains Mono, 22 px panels, spring motion, violet→cyan | Same typography, surfaces, radii and motion. **Its own accent** replaces violet→cyan (my call, picked in Claude Design), so the two apps read as siblings, not the same app. |

## 4. The main window (Claude's call, given by Nate: "whatever you decide")

What you see first when Alpha is halfway through a long job:

```
┌────────────┬──────────────────────────────────────────┬──────────────────────┐
│ Sessions   │ MISSION BAR                               │ Pane dock            │
│ (rail)     │ objective · done-criteria ✓✓✗ · plan 4/7  │ [Terminal][Changes]  │
│            │ · now: "fix the parser" · $0.00 · 38 min  │ [Browser][Files]     │
│ ● running  ├──────────────────────────────────────────┤ [Tasks][Side chat]   │
│ ◐ waiting  │ Conversation                              │ [Agents][Tools]      │
│ ✓ done     │  Alpha's messages, tool cards, diffs,     │ [Memory]             │
│ 📌 pinned   │  surprise markers, decision chips         │                      │
│            ├──────────────────────────────────────────┤                      │
│ + New      │ Composer: mode · cortex · attach · shot   │                      │
└────────────┴──────────────────────────────────────────┴──────────────────────┘
                                                          ◯ bubble (floats)
```

- **The Mission bar is the first thing you read.** It holds the objective in your words, each done-criterion with its last result, the plan with the current subgoal, the step, cost and time budgets, and which cortex is plugged in. Clicking it opens the job record: constraints, decisions, failures and procedures, each with its status (reliable, outdated, contradicted). This is the visible form of "Alpha holds its own purpose".
- **The conversation.**
  - Tool calls show as compact cards, and each card shows the prediction next to the outcome.
  - A wrong prediction gets a surprise marker.
  - A decision Alpha records shows as a chip you can pin, edit or overrule. Overruling writes a constraint.
- **The composer.**
  - The permission mode (plan / default / accept-edits).
  - A cortex picker: Ollama models now, frontier models at deployment.
  - Attach files, take a screenshot, and pick a folder from This PC.
- **The pane dock.** The right side holds any pane as a tab or a split, and a pane can be torn out into its own window.

## 5. Sessions, accounts and memory

- **Session controls:** new, fork (from any message), pin, rename, archive and delete. Sidebar status is running, waiting for you, ready for review, or done. Sessions can be grouped by project and searched.
- **One central memory** (my call; Nate proposed it as an option). All sessions of every user write to Alpha's one memory. Alpha's people organ already tells people apart, and here it is backed by the signed-in account, so it no longer rests on inference alone. Each account gets session tokens, and recall is filtered to the account unless the person shares.
- The app shows this plainly: in "Your Alpha" (§8) and on the Memory canvas you see what Alpha knows about you, where each item came from, and you can correct or delete it.

## 6. Panes

| Pane | Contents |
|---|---|
| **Terminal** | A real PowerShell (ConPTY) per session in the job's worktree. Alpha's commands show there as they run, and you can type in the same terminal. Tabs for more shells; Git Bash as an option. |
| **Changes** | A file list and a diff (unified or split) of everything the session changed. Per-hunk accept or revert. Commit, branch, push and opening a PR through GitHub, each needing your click. CI status for the PR. "Put on the ground" means apply the worktree's changes to your checkout. |
| **Browser** | A built-in browser (a Tauri child webview) per session. Alpha can open pages, read them, click, fill and screenshot, and preview its dev servers. Cookies are per session or shared (a setting). There is an allowed-sites list. |
| **Files** | A project tree of the worktree. Changed files are marked, and files open in a read-only viewer with syntax highlighting. Quick open by name. |
| **Tasks** | Background tasks and subagents with live output, stop, and "keep awake while this runs". |
| **Side chat** | A second conversation with Alpha about the session. It never changes the job unless you send it something. |
| **Screenshot** | Capture the screen, a window or a region (a Rust capture command), annotate it, and attach it to the composer. Alpha can ask for one. |

## 7. The canvases (xyflow, from Edix)

**Agents.**
- Every agent of a session is shown live: Alpha (the main loop) and its specialists (runtime design §4). Each shows its specialty, objective, current step, the cortex it runs on, budget used, its specialty's track record, and a state: running, blocked, waiting, done or failed.
- Specialists share one state, so edges show who spawned whom and which job-record entries each one wrote and read, not chat messages. An entry is drawn unverified until a tool result or Alpha confirms it.
- You can view one agent alone or the whole team.
- **The resting ground:** agents that finished are parked with what they learned (a summary, the procedures they found). Alpha can wake one for a similar job instead of starting cold, and you can see when it does.

**Tools.**
- Built-in tools, forged tools and plugin tools (Python and MCP) as nodes.
- Each tool shows its version, its tests, how often it was used, its success rate and its permissions.
- The forge lifecycle is drawn: proposed → tested → judged → registered → in use → retired.
- A tool's history shows which job created it and which jobs it helped.

**Memory.**
- Everything Alpha knows for this user, or for this session, drawn as a graph: people, facts, decisions, procedures, projects and episodes.
- Each node carries where it came from (lived, told, read, inferred), how strong it is, and whether it is stale.
- A time scrub replays how the memory grew. A "why do you believe this" trail goes back to the step or message that taught it.
- Filters by kind, source and project. You can correct, merge or forget a node, and it is gone from Alpha's memory too.
- It is Obsidian-like in feel but alive: nodes Alpha is recalling right now light up while it works.

## 8. Settings overlay (six tabs)

Nate's list from Claude Code, adapted. Items that make no sense for Alpha Code are dropped.

1. **Code**
   - Branch prefix (default `alpha-code`).
   - Label sessions by status.
   - Default transcript view.
   - Several agents at once (dynamic workflows).
   - Prompt suggestions.
   - Summary and next steps.
   - "When you ask for an unrelated task".
   - Output style.
   - Pull requests: open automatically, as draft, auto-fix, auto-archive after merge.
   - Tools: browser tools, auto-open files Alpha writes, keep cookies, allowed sites.
   - Local development: allow bypass permissions mode (with the warning), keep awake while working, keep awake on battery, archive inactive sessions, worktree location.
   - Folders: the This PC list, pin and remove.
   - Remote Control is listed as "coming later".
2. **Notifications**
   - Push: finished responses, scheduled tasks, session updates, permission requests.
   - Email (later, with Aretlyx accounts).
   - On this computer: flash the taskbar when Alpha needs you.
   - Alpha Code raises OS notifications through the Tauri notification plugin.
3. **Capabilities**
   - Artifacts (files Alpha makes open beside the chat).
   - Charts and diagrams in chat.
   - Create and edit files; use the internet while making files; allowed download sites.
   - Voice: language, voice, speed (Alpha's Kokoro / OpenVox voices).
   - Site permissions for the built-in browser.
   - Computer use: enable, unhide apps when done, denied apps.
   - Preferred browser.
   - Connectors: when to load them, suggest connectors.
   - "Switch cortex when a message is refused".
4. **Your Alpha**
   - Instructions for Alpha.
   - Memory switches: search past sessions, learn from sessions, include sensitive topics.
   - Your memory: see, add, edit and delete, which opens the Memory canvas filtered to you.
   - Import memory from another AI; export memory as Markdown.
   - Alpha's identity: its name, persona and values. You can read them, and they are Alpha's own (not editable).
5. **Customize**
   - Connectors (MCP servers, Aretlyx first), skills and plugins: install, enable, configure, remove.
   - Each shows its tools and permissions.
6. **Appearance**
   - Theme (dark, light, system), accent and density.
   - Fonts and size; transcript width.
   - Bubble size and default edge.
   - Motion: full or reduced.

## 9. How it's built

- **Where** (my call): `desktop/` in `Alpha_Project`, on the `Alpha_Code` branch, so the UI and the Python mind ship together. Shared pieces are copied from Aretlyx (no runtime dependency on the Reclip repo). The product name is "Alpha Code" with identifier `com.alpha.code`.
- **Stack:** Tauri 2, React 18 with TypeScript, Tailwind, framer-motion, lucide icons and `@xyflow/react`, all as in Aretlyx. Builder's choices from a short list:
  - terminal: xterm.js with a ConPTY PTY crate in Rust;
  - diffs: a small diff viewer;
  - memory graph: a WebGL graph library that holds thousands of nodes;
  - browser: a Tauri child webview;
  - screenshots: a Rust capture crate.
- **The contract:**
  - The UI talks to Alpha Code over one local JSON-RPC 2.0 WebSocket that `python -m Alpha_Code serve` will open: sessions, job record, events, canvases, memory, settings.
  - The Rust side owns this computer: PTY, files in allowed folders, hardware scan, keep-awake, screenshots, downloads, notifications, the browser webview.
  - In the UI-first phase a mock server written in TypeScript plays recorded sessions through that same contract, so every screen can be clicked through with realistic data: a long job mid-way, subagents, a surprise, a permission ask, a memory graph of a few hundred nodes.
- **Steps:**
  1. Claude Design. First a **Design System** artifact: Aretlyx's tokens with Alpha Code's accent, type, the bubble, panels, cards, tool cards, chips and the pane dock. Then a **Design** artifact with one artboard per screen: the main window mid-job, empty state, each pane, each bubble panel, the three canvases, all six settings tabs, a permission ask, notifications. Nate reviews and changes them until they're right.
  2. A plan for the app on mock data, built and checked screen by screen against the artboards.
  3. Plan 1 (the runtime), then `serve`, then the app is switched from the mock to the real Alpha Code.

## 10. Beyond Claude Code (the first set)

- **The Mission bar and the job record:** purpose, constraints and decisions always visible and correctable.
- **Prediction against outcome** on every tool card, with surprise markers.
- **Decision chips** you can overrule, which turn into constraints.
- **The resting ground:** agents that keep what they learned and are woken for similar work.
- **The forge drawn live:** tools Alpha builds for itself, with their track record.
- **A living memory graph** with provenance, staleness, a time scrub and "why do you believe this".
- **Cortex swap mid-session:** the Mission bar, memory and tools stay the same, which shows that Alpha is not the model.
- **Bridge-aware local models:** which Ollama models fit this GPU, downloaded through Downloads.
- **Alpha's proposals:** jobs Alpha thinks are needed, waiting in the sidebar for your yes. It never starts them unasked (runtime design §12).

## 11. Calls made by Claude (check these)

- The main window opens on the Mission bar plus the conversation, with panes docked on the right.
- Render is renamed **Bridge**; This PC becomes the place where folder access is granted.
- One central memory filtered by account, rather than one memory per account.
- Alpha Code gets its own accent, and every other token comes from Aretlyx.
- The app lives in `desktop/` of Alpha_Project; code is copied from Aretlyx, not shared.
- The settings items with no meaning yet (cloud sessions, Remote Control, email, Dispatch) are shown as "coming later" rather than hidden, except Dispatch, which is dropped.
- Alpha's identity is shown in Your Alpha but is not editable.

## 12. Left to the builder

The exact libraries from the short lists in §9; the JSON-RPC method names and event shapes; the mock sessions' content; keyboard shortcuts; the empty and error states beyond the artboards.
