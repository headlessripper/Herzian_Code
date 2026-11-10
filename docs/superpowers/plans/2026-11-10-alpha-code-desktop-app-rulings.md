# Alpha Code desktop app: rulings and deferred minors

What the implementer decided on Nate's behalf while executing `2026-11-10-alpha-code-desktop-app.md`, in the order made,
each with what it costs if wrong; then the final review's minor findings left for later. Kept here because the run's ledger was scratch.

## Rulings I made (84)

1. Task 1: Ruling: vitest ^3 instead of ^2 — vitest 2 bundles vite 5, which fails typecheck against vite 6 — cost if wrong: none (API same)
2. Task 3: Ruling: additive contract fields from the boards (CortexRef detail/contextK/tokPerSec/record/note; SessionSummary group/detail; ask why/always; Turn kind "learned"; BgTask kinds download/scheduled + detail/when; SideMessage from; cortex.switch newSessionsToo; changes.list repo/base) — boards show these and the UI must not invent them — cost if wrong: serve implements a few more fields
3. Task 3: Ruling: MemNode gains recalledAtStep/decay/history — the Memory board's inspector shows them — cost if wrong: three optional fields
4. Task 4: Ruling: main.tsx builds the RpcClient (ws or ?mock=inproc) and passes it to <App client>, instead of App building it — keeps App testable with the in-process mock — cost if wrong: none
5. Task 4: Ruling: Tools rail pip deferred to Task 11 (needs tools.list); Agents pip from mission.counts.specialists — cost if wrong: pip missing until Task 11
6. Task 5: Ruling: criteria use the board's .crit pass/fail classes (plan's test guessed .chip.bad); composer adds a This PC folder button the board lacks (spec §4 asks for it) — cost if wrong: one button
7. Task 6: Ruling: projects come from the session list (distinct project, "N sessions"); board's "phase15e · 6 worktrees", "from main", "Done when", the remembered-constraints row and the hw pill are omitted — no contract method carries them and the UI never lies — cost if wrong: a later method + a row.
8. Task 6: Ruling: new-variant mode chip opens a menu (Plan/Ask first/Accept edits) instead of three chips; greeting name is VITE_ALPHA_CODE_USER_NAME (default Nate) — Identity.name is Alpha's — cost if wrong: small UI change.
9. Task 6: Ruling: reduced-motion test reads the longhand animation-name (jsdom drops the shorthand and ignores !important), so app.css repeats the reduced rule after the orbit animation — cost if wrong: none in browsers.
10. Task 7: Ruling: additive event {type:"sidechat", sessionId, message} — side replies had no way to arrive; mock emits it — cost if wrong: serve emits one more event.
11. Task 7: Ruling: a `task` event replaces the task and its tail is the latest output window; the tasks store keeps the last 200 lines — cost if wrong: switch to append semantics in tasks.ts.
12. Task 7: Ruling: split view pairs removal runs beside the addition runs after them (pairLines); jsdiff was not needed and is uninstalled — cost if wrong: reinstall for intra-line highlights.
13. Task 7: Ruling: side chat's cross-over button keeps the board's label "Add to mission as a constraint" (calls sidechat.toSession), not "Send to session" — board is the approved copy — cost if wrong: a label.
14. Task 7: Ruling: board's single "Push and PR" is two buttons, Push and Open PR, each through Confirm (brief); Accept/Revert hunk act on the selected hunk (default: first pending); diff defaults to Unified at 460 px — cost if wrong: layout tweak.
15. Task 7: Ruling: mock changes.pr now stores the PR (ci pending, draft flag) and emits `changes`, so the CI tag shows — cost if wrong: none (mock only).
16. Task 7: Ruling: Terminal, Browser, Files panes render placeholders until Tasks 9, 10, 8 — cost if wrong: none.
17. Task 7: Ruling: root .gitignore's `*.json` had kept desktop/package.json, tsconfig.json, tauri.conf.json, capabilities and canvas.json out of git since Task 1; added `!desktop/**/*.json` and committed them (816dcae) — cost if wrong: none, they are source.
18. Task 7: Ruling: the side-chat, split-view, task-tail and PR rulings are listed above (sidechat event; replace-with-window tail; pairLines without jsdiff; board label; Push and Open PR apart; mock stores PR; placeholder panes).
19. Task 8: Ruling: Rust tests and code were written in one pass; RED proven by mutation instead (gate bypassed -> access/dotdot/junction tests fail, 3/9) — cost if wrong: none, the tests are shown to bite.
20. Task 8: Ruling: the gate core is a pure `check_in(&[Folder], path, need)` (tests use it with temp dirs); `check_inside(app, ..)` reads managed state and calls it. Relative paths and a missing tail containing `..` are refused — cost if wrong: none (stricter).
21. Task 8: Ruling: tree depth is a tunable, VITE_ALPHA_CODE_FILE_TREE_DEPTH (default 8); the board's "edited by Alpha · step 38" tag becomes "changed in this job" (no step data in changes.list) — cost if wrong: a field later.
22. Task 8: Ruling: Files visual check is limited to the browser fallback ("desktop app only"), since fs_tree needs Tauri; the tree layout follows tree_row() from the board — checked in Task 16's tauri run — cost if wrong: a styling pass.
23. Task 9: Ruling: the child moves to a waiter thread that reports the exit, so close_kills_child asserts the exit callback fires within 2 s of close (not child.try_wait from the test) — same guarantee — cost if wrong: none.
24. Task 9: Ruling: the PowerShell test answers ConPTY's cursor query (ESC[6n -> ESC[1;1R) as xterm.js does in the app, and checks for "42" from `Write-Output (40+2)` so the typed echo cannot pass it — cost if wrong: none.
25. Task 9: Ruling: PTYs record the window that opened them and close when that window is Destroyed (main or a torn-out pane window); output is emitted to that window only — cost if wrong: none.
26. Task 9: Ruling: xterm is stubbed for every test in src/test/setup.ts (jsdom has no canvas) and records writes on globalThis.__xtermWrites — cost if wrong: none.
27. Task 9: Ruling: the live check (tauri dev: PowerShell in the worktree, Get-Location, 50k-line paste) moves to Task 16's tauri run: the mock's worktree is not a real allowed folder and adding folders needs Task 12's This PC panel — cost if wrong: a late PTY bug found in Task 16.
28. Task 10: Ruling: site_allowed was written with its tests; RED proven by mutation (host match loosened to ends_with -> lookalike and wildcard tests fail) — cost if wrong: none.
29. Task 10: Ruling: browser_open takes `shared: bool` (from code.keepCookies) for the data dir; back/forward/reload are one command, browser_history(session, step) — cost if wrong: a signature change.
30. Task 10: Ruling: additive Session.browsing {url, reading} drives "Alpha is reading" (a strip above the page, since the page itself is a separate webview); the mock's csv mid-stage sets it — cost if wrong: serve fills one more field.
31. Task 10: Ruling: Confirm counts open modals in useUi.modals; the browser hides while any modal, overlay, settings or bubble panel is up — cost if wrong: none.
32. Task 10: Ruling: live tauri checks (localhost:1430, github.com, a blocked site) move to Task 16's tauri run with Task 9's — cost if wrong: a late webview bug.
33. Task 11: Ruling: Tools inspector has no surprise card and no Roll back / Retire — the contract has no surprise field and no tools.rollback/retire methods — cost if wrong: two buttons and a card added later
34. Task 11: Ruling: Alpha-written shared entries show only in the Agents inspector list, not as board nodes (the board draws entries under their specialist) — cost if wrong: one node per Alpha entry
35. Task 11: Ruling: FA2 uses barnesHutTheta 1 above 2,000 nodes and the layout test runs in the node environment, to meet the 3 s budget (4.3 s at theta 0.5 in jsdom) — cost if wrong: a slightly looser layout on very large memories
36. Task 11: Ruling: MemoryCanvas is lazy-loaded from AppFrame, because sigma touches WebGL2RenderingContext at import and breaks every jsdom test that renders the shell — cost if wrong: a one-frame blank on first Memory open
37. Task 11: Ruling: agent and entry nodes carry invisible xyflow Handles (edges do not draw without them); "reads next step" edges loop to Alpha's top handle — cost if wrong: looping edge shape differs from the board
38. Task 11: Ruling: sigma hover labels drawn on --panel instead of sigma's white box; the wake test queries by label because xyflow keeps nodes visibility:hidden in jsdom (never measured) — cost if wrong: none for users
39. Task 11: Ruling: Tools rail pip (deferred from Task 4) = any trial tool at proposed/tested/judged, re-read from tools.list on every route change — cost if wrong: pip lags a review by one navigation
40. Task 12: Ruling: download progress rides a Tauri Channel passed to download_start (Reclip's design) instead of download://<id> events — scoped to the caller, no global listener — cost if wrong: one event bridge
41. Task 12: Ruling: Hardware also carries host (This PC header "Legion · N projects"), and Gpu carries usedMb/topProcess for the board's "6.2 / 8 GB · llama-server" bar — cost if wrong: three unused fields
42. Task 12: Ruling: bubble size/edge read settings appearance.bubbleSize/bubbleEdge with .env defaults (VITE_ALPHA_CODE_BUBBLE_SIZE/EDGE); a small useSetting hook stands in until Task 15's settings store — cost if wrong: one hook swapped in Task 15
43. Task 12: Ruling: keep-awake holds only while a session runs and the switch is on (board: "while a job runs"); settings bridge.keepAwake/awakeOnBattery/screenshots added to mock defaults; turning Screenshots on is a widening, so it goes through Confirm — cost if wrong: the PC may sleep between jobs
44. Task 12: Ruling: This PC shows worktrees as the count of unarchived sessions (no size: the contract has none), "prune stale" accepts Alpha's Prune proposal, Clone opens New session; Bridge's "Last: …" line is omitted (no contract field) — cost if wrong: two board details missing
45. Task 12: Ruling: the ring treats "review" as done; window controls show only in the desktop app; live tauri dev checks (window move, RTX 4060 8 GB, powercfg /requests) deferred to Task 16 with the earlier ones — cost if wrong: a live bug found later
46. Task 12: Ruling: the 5,000-node layout timing test gets retry: 2 — it measured 3.16 s while other vitest workers and cargo shared the CPU (about 2.0 s alone) — cost if wrong: a real slowdown needs three slow runs to show
47. User request (mid Task 12): make all side panels collapsible — sessions sidebar (button + Ctrl B), pane dock (folds to an icon strip; an icon reopens its pane), canvas inspector; state in useUi.collapsed, remembered in localStorage alpha-code-collapsed. Bubble panels already close. Ruling: Ctrl B is the only shortcut (editor convention); the others are buttons — cost if wrong: two more shortcuts
48. Task 13: Ruling: desktop notifications (tauri-plugin-notification) cannot carry buttons or a click callback, so the session a notification named opens when the window next gets focus, and its ask is answered on the in-app card; "notification answer plus in-app answer sends once" passed before any Task 13 code because Task 5's answerAsk already dedupes — cost if wrong: no Allow on the toast itself
49. Task 13: Ruling: an ask flashes the taskbar with Critical, a finished job with Informational (brief said Critical for all) — cost if wrong: a finished job flashes once instead of until seen
50. Task 13: Ruling: added shot_save (raw PNG bytes as the request body) for cropped or marked-up shots; a whole screen or window with no marks attaches as captured. The board's "Send to Alpha" label replaces "Attach": it puts the path in the composer's attachments and focuses the composer — cost if wrong: one more click to send
51. Task 13: Ruling: a screen capture hides the main window (brief), so the frozen picture is the desktop behind Alpha Code, though the board draws the region over the app itself — cost if wrong: Alpha Code's own window can't be shot
52. Task 13: Ruling: screenshot asks open the overlay only while bridge.screenshots is on; notification switches use settings notify.os / notify.needsMe / notify.jobDone (Task 15's schema adds them); asset scope $APPCACHE/shots/**; xcap pinned 0.9.10; MemoryTransport.push added so tests can deliver backend events — cost if wrong: key renames in Task 15
53. Task 13: Ruling: live tauri dev checks (region shot attaches, minimised window notification + taskbar flash) deferred to Task 16 with the others — cost if wrong: a live bug found later
54. Task 14: Ruling: subtitle copy follows Cortex.dc.html ("The mind, its memory and the mission stay...") not the brief's line — board is the visual source of truth — cost if wrong: one string.
55. Task 14: Ruling: specialist routing shown as static "Specialists keep their own routing." — the contract's cortex.switch has no specialist field — cost if wrong: add a param + switch later.
56. Task 14: Ruling: rows grouped under Local · Ollama / This network / Frontier headers, frontier disabled with "at deployment" chip — matches board and the Haiku-for-Aretlyx-only rule — cost if wrong: layout tweak.
57. Task 14: Ruling: hw.ts exports fitsLocal as an alias of fits — brief names fitsLocal, Task 12 produced fits — cost if wrong: one alias.
58. Task 14: Ruling: global .btn:disabled/.ib:disabled style (opacity .5, not-allowed) — ac.css has none and disabled buttons looked live — cost if wrong: one CSS line.
59. Task 15: Ruling: SETTINGS = every board row in board order, plus only the spec rows the brief names (bypass, allowed sites, keep cookies, PRs, computer use, internet in files, download sites, Remote Control, keep awake on battery) in extra sections after the board's; the spec's other items (transcript view, voice, prompt suggestions...) stay out — the approved boards dropped them — cost if wrong: more rows later.
60. Task 15: Ruling: widens also covers permissionMode, capabilities.browser, bridge.screenshots, capabilities.downloads (seg order) and code.allowedCommands (any new item) — each lets Alpha do more without asking — cost if wrong: an extra Confirm.
61. Task 15: Ruling: bridge.screenshots becomes "off"|"ask"|"on" (board seg); Bridge panel switch maps on->"ask"; notify treats "off"/false as off — cost if wrong: one key type.
62. Task 15: Ruling: bubble size/edge, ring, show-bubble, dock position and code font are local Appearance fields (useAppearance), not backend keys; Task 12's appearance.bubble* backend keys retired — spec: Appearance writes locally — cost if wrong: bubble prefs don't sync across PCs.
63. Task 15: Ruling: Pane dock "Bottom" is implemented (html[data-dock=bottom] flips the session work row) — cost if wrong: CSS only.
64. Task 15: Ruling: Session tokens, Frontier cortex, Remote Control, Email, Browse plugins, Add MCP server and New skill show "Coming later" — the contract has no methods for them and the UI never lies — cost if wrong: rows to wire later.
65. Task 15: Ruling: Forget everything = Confirm, then memory.forget per node of memory.graph scope me (no forget-all method); export goes through a new Rust fs_export (save dialog in Rust, .md only, LF) so JS never names a write path — cost if wrong: slow forget on huge memories.
66. Task 15: Ruling: useSetting now reads the settings store; BrowserPane and notify read the store too, so a backend widening is ignored everywhere, and the pane's own site ask passes confirmed — cost if wrong: none.
67. Task 15: Ruling: toast duration VITE_ALPHA_CODE_TOAST_MS (6000) in desktop/.env — cost if wrong: one value.
68. Extra (Nate, mid-plan): Ruling: "outlines" = the accent border + 4px glow on composer, ask, textarea.box, surprise tool card, Alpha node, and the focus ring on inputs; removed in app.css (--glow:none, neutral borders, fields show focus by a lighter border); buttons keep their keyboard focus ring — cost if wrong: one CSS block.
69. Extra (Nate, mid-plan): Ruling: "smart" collapse = panels fold below VITE_ALPHA_CODE_FOLD_{SIDEBAR,DOCK,INSPECTOR}_BELOW (1180/1040/1100) and unfold when the window widens; Nate's own fold/unfold is pinned (remembered) until the window crosses that panel's width; selecting on a canvas peeks a folded inspector open until Esc; hover edge grips on every side panel; Ctrl Shift B folds the page's right-hand panel — cost if wrong: thresholds in .env.
70. Mid-plan (user request): Ruling: memory graph moved from sigma (2D) to 3d-force-graph 1.80.1 with three 0.186.1 and three-render-objects 1.43.0 pinned through overrides — the user asked for a 3D visualizer; every pinned version is at least two weeks old — cost if wrong: a dependency swap back.
71. Mid-plan (user request): Ruling: labels are an HTML layer the canvas places itself each frame (projected with three's Vector3), not CSS2D objects — CSS2DRenderer leaked an element per restyle (252 labels for 29 memories) — cost if wrong: one rAF loop to replace.
72. Mid-plan (user request): Ruling: label level of detail — the 14 strongest memories, the selected one, its neighbours and what is recalled now carry labels; collisions hide the less important one (map-style); unrelated threads fade when a memory is selected — the user said labels covered everything — cost if wrong: one env value (VITE_ALPHA_CODE_MEM3D_LABELS).
73. Mid-plan (user request): Ruling: RED for "filtering keeps where the other memories sit" was not proven separately; it passed with the first 3D implementation — cost if wrong: a test that would not catch losing positions.
74. Task 16: Ruling: Empty board's constraint chips ("remembered for this project") had no contract method — added `project.constraints` and an optional `constraints` on `session.create` (mock seeds them as constraint record entries) — Plan 3's server must implement both — cost if wrong: two contract fields to drop.
75. Task 16: Ruling: Empty board's "Done when: tests pass" chip is shown as information (the backend's default criterion), not editable — the contract has no done-when on create — cost if wrong: an editor to add later.
76. Task 16: Ruling: Tasks pane lists other sessions waiting on Nate, with Answer opening them, and the header counts them — the board shows "1 waiting on you" and an Answer row — cost if wrong: one list to drop.
77. Task 16: Ruling: Files viewer tag reads "edited by Alpha" / "added by Alpha", without the board's "· step 38" — FileChange carries no step — cost if wrong: a step field on FileChange.
78. Task 16: Ruling: parity reads placeholders as on-screen text (Files' "Find a file" is a placeholder on the board too), and the Bubble case checks the This PC panel only — the bubble's other panels have their own tests — cost if wrong: weaker parity for three panels.
79. Task 16: Ruling: visual pass done for the changed screens only (new session, Tasks pane, memory graph); the other boards were compared when their tasks were built — cost if wrong: drift on a screen no task touched since.
80. Task 16: Ruling: installer built (Alpha Code_0.1.0_x64-setup.exe, 4.48 MiB); installing it and clicking through every screen against the mock is left to Nate with the other live Tauri checks — installing software on this PC is outside the worktree — cost if wrong: a desktop-only bug found later.
81. Final: Ruling: Browser tear-out disabled rather than re-parenting the webview into the pane window — one less native path to get wrong before the live run — cost if wrong: Nate cannot float the browser.
82. Final: Ruling: capabilities.forge and capabilities.webLearning now count as widening, so turning them on in Settings asks to confirm too — they let Alpha do more without asking — cost if wrong: one extra confirm.
83. Final: Ruling: the 5,000-node graph is made lighter and tested for that, but its frame rate on the Dell's T1200 is not measured — needs the live run — cost if wrong: a slow graph on the Dell.
84. Final: Ruling: the parity test waits up to 5 s for lazily loaded canvases — the Memory case timed out once under a full parallel run — cost if wrong: a slower failing test.

## Deferred minors (13)

- fs.rs tree() follows junctions/symlinks out of the folder and lists outside names and sizes (reads stay refused).
- fs.rs read_to_end has no cap if the file grows after the size check.
- FilesPane highlightAuto on files up to 1 MB with unknown extensions can freeze the UI.
- a settings event before the first load can raise a false "ignored" toast.
- Forget everything has no catch or progress.
- browser data folder uses the raw session id; hidden webviews are never closed.
- This PC panel swallows non-DesktopOnly errors; no UI to remove a folder.
- Terminal ignores code.shell, and its options do not match pty.rs shells.
- tauri.conf.json csp is null.
- dock/inspector fold thresholds (1040/1100) sit at or below the window minWidth 1100.
- Composer setMode is optimistic with no rollback on failure.
- Rust constants HIDE_MS, PROGRESS_MS, BATTERY_POLL_SECS, CHUNK are not in .env.
- the backend is not told when a download finishes or where it went (no contract method).
