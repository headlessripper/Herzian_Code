// The approved boards' own data, verbatim: the boards' text is the fixture.
import type { RunSettings, LocalModel, ModelFolder, HfRepo, HfCard, HfFile, EnvItem, DevStatus,
  AgentGraph, BgTask, Connector, CortexRef, Download, FileChange, Identity, Mission, Proposal, RecordEntry, Session,
  SessionSummary, Settings, SideMessage, ToolNode, Turn,
} from "../src/contract/types";

export type Stage = "mid" | "done";

export const CORTEXES: CortexRef[] = [
  { id: "qwen2.5-coder:7b", label: "qwen2.5-coder:7b", where: "local", detail: "Ollama \u00b7 this PC", contextK: 32, tokPerSec: 41, record: "code 37/42", sizeGb: 4.7, fitsGpu: true, available: true },
  { id: "qwen3.5-9b", label: "Qwen3.5-9B", where: "remote", detail: "llama-server \u00b7 Headless-X7:8080", contextK: 64, tokPerSec: 28, record: "planning 12/14", note: "best record on planning in this project", available: true },
  { id: "qwen3:8b", label: "qwen3:8b", where: "local", detail: "Ollama \u00b7 this PC", contextK: 32, tokPerSec: 38, record: "investigation 18/21", note: "the Investigator uses it now", sizeGb: 5.2, fitsGpu: true, available: true },
  { id: "anthropic:claude-opus-5-5", label: "Claude Opus 5.5", provider: "anthropic", model: "claude-opus-5-5", where: "frontier", detail: "claude-opus-5-5", contextK: 200, note: "needs an API key", costPerMTok: 15, available: false,
    needsKey: true, hasKey: false, keyUrl: "https://console.anthropic.com/settings/keys", keyHint: "sk-ant-…",
    suggest: ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
    setup: ["console.anthropic.com: sign in, add credits under Billing.", "Settings > API Keys > Create Key, copy it, paste it here."] },
  { id: "openrouter:anthropic/claude-sonnet-5-5", label: "OpenRouter", provider: "openrouter", model: "anthropic/claude-sonnet-5-5", where: "remote", detail: "anthropic/claude-sonnet-5-5", note: "needs an API key", available: false,
    needsKey: true, hasKey: false, keyUrl: "https://openrouter.ai/settings/keys", keyHint: "sk-or-…",
    setup: ["openrouter.ai: sign in and buy credits.", "Keys > Create key, paste it here.", "Pick any of its models below."] },
];

const summary = (id: string, title: string, status: SessionSummary["status"], pinned: boolean, elapsed: string, group: SessionSummary["group"], project = "Alpha_Project", detail?: string): SessionSummary =>
  ({ id, title, project, status, pinned, archived: false, updatedAt: "2026-11-10T18:00:00Z", elapsed, group, detail });

export function sessions(stage: Stage): SessionSummary[] {
  return [
    summary("csv", "CSV importer: quoted newlines", stage === "done" ? "review" : "running", true, stage === "done" ? "52m" : "38m", "Today", "csvio", stage === "done" ? "done \u00b7 ready for review" : "step 41 of 200"),
    summary("httpx", "Upgrade httpx to 0.28", "waiting", true, "2m", "Today", "csvio", "waiting on you \u00b7 push"),
    summary("flaky", "Flaky test in test_people", "done", false, "3h", "Today", "Alpha_Project", "done \u00b7 3h ago"),
    summary("macos", "Port the bridge to macOS", "failed", false, "5h", "Today", "Reclip", "stopped \u00b7 budget"),
    summary("proof", "Proof run: harder claims", "done", false, "Mon", "This week"),
    summary("soak", "Memory soak, 90 days", "done", false, "Sun", "This week"),
  ];
}

export const PROPOSALS: Proposal[] = [
  { id: "prune", title: "Prune 6 stale worktrees", why: "6 worktrees from finished jobs hold 2.4 GB", project: "Alpha_Project" },
];

const CRITERIA_MID: Mission["criteria"] = [
  { id: "c1", label: "pytest tests/io", command: "pytest tests/io", last: "pass" },
  { id: "c2", label: "pytest tests/api", command: "pytest tests/api", last: "fail" },
  { id: "c3", label: "ruff check", command: "ruff check", last: "unknown" },
];

export function mission(stage: Stage): Mission {
  const done = stage === "done";
  return {
    objective: "Make the CSV importer accept quoted newlines without breaking the public API",
    criteria: CRITERIA_MID.map(c => ({ ...c, last: done ? "pass" : c.last })),
    plan: {
      steps: ["Reproduce the split row", "Find where quote state resets", "Write a failing test", "Fix the tokenizer's quote state", "Keep read_csv() lazy", "Benchmark a 200 MB file", "Run every check"],
      current: done ? 7 : 4,
    },
    now: done ? "All done-when checks pass" : "fix the tokenizer's quote state",
    step: done ? 57 : 41, maxSteps: 200,
    costUsd: 0, minutes: done ? 52 : 38, maxMinutes: 60,
    cortex: CORTEXES[0],
    counts: { decisions: done ? 4 : 3, constraints: 1, specialists: done ? 0 : 2 },
  };
}

export const DECISION: RecordEntry = { id: "r-dec-38", kind: "decision", text: "Keep read_csv() lazy; the tokenizer buffers one quoted field", by: "Alpha", step: 38, status: "reliable" };

export function record(stage: Stage): RecordEntry[] {
  const r: RecordEntry[] = [
    { id: "r-con-1", kind: "constraint", text: "Don't change the public API", by: "Nate", step: 1, status: "reliable" },
    { id: "r-dec-12", kind: "decision", text: "Reproduce with a two-line fixture before touching the tokenizer", by: "Alpha", step: 12, status: "reliable" },
    { id: "r-dec-30", kind: "decision", text: "Fix it inside the tokenizer, not in read_csv()", by: "Alpha", step: 30, status: "reliable" },
    DECISION,
    { id: "r-fail-39", kind: "failure", text: "Buffering whole rows doubled memory on the 200 MB file", by: "Test runner", step: 39, status: "confirmed" },
    { id: "r-inv-40", kind: "investigation", text: "read_csv() is iterated lazily in 3 places: cli.py:41, export.py:88, stream.py:12", by: "Investigator", step: 40, status: "unverified" },
  ];
  if (stage === "done") {
    r.push({ id: "r-dec-55", kind: "decision", text: "Keep the benchmark out of the default test run", by: "Alpha", step: 55, status: "reliable" });
    r.push({ id: "r-proc-57", kind: "procedure", text: "run tests/io first: 9 s, and it catches tokenizer breaks", by: "Alpha", step: 57, status: "reliable" });
  }
  return r;
}

export function turns(stage: Stage): Turn[] {
  const t: Turn[] = [
    { kind: "user", id: "t1", text: "Quoted fields with newlines in them split into two rows. Fix it, and don't change the public API." },
    { kind: "alpha", id: "t2", step: 38, text: "Found it: the tokenizer resets its quote state at every line break. I'll keep the fix inside the tokenizer so `read_csv()` keeps returning an iterator." },
    { kind: "tool", id: "t3", step: 38, tool: "edit", target: "csvio/tokenizer.py \u00b7 quote state", ms: 400, expected: "one hunk, the quoted-newline branch", got: "1 hunk, +6 \u22122", surprise: false },
    { kind: "tool", id: "t4", step: 39, tool: "run_tests", target: "pytest tests/api -q", ms: 3410, expected: "all 48 pass; the API was not touched", got: "2 failed: read_csv() now returns a list, not an iterator", surprise: true, replanned: "keep the iterator; buffer one quoted field inside the tokenizer" },
    { kind: "decision", id: "t5", entry: DECISION },
  ];
  if (stage === "mid") {
    t.push({
      kind: "ask", id: "t6", askId: "ask-41", step: 41, title: "Alpha wants to run a command", reason: "not on the allow-list",
      command: "uv pip install pytest-benchmark==5.1.0", why: "To check the buffer doesn't slow large files. Installs always need your yes.", always: "uv pip",
    });
  } else {
    t.push({ kind: "alpha", id: "t7", step: 57, text: "Done. Quoted fields can hold newlines now, `read_csv()` still streams, and all three checks pass. Two files changed; the benchmark shows no slowdown on a 200 MB file (1.9 s before, 1.9 s after)." });
    t.push({ kind: "learned", id: "t8", step: 57, entry: { id: "r-proc-57", kind: "procedure", text: "run tests/io first: 9 s, and it catches tokenizer breaks", by: "Alpha", step: 57, status: "reliable" }, from: "the surprise at step 38" });
  }
  return t;
}

export function csvSession(stage: Stage): Session {
  return {
    summary: sessions(stage)[0], mission: mission(stage), turns: turns(stage), mode: "default",
    branch: "alpha-code/20261110-0412", worktree: "C:/Users/nateg/.alpha-code/worktrees/csvio/20261110-0412", record: record(stage),
    browsing: stage === "mid" ? { url: "http://localhost:8000/docs/reading", reading: "Quoted fields may contain the delimiter, the quote character doubled, and line breaks." } : undefined,
  };
}

/** The other sessions open with a short record of their own. */
/** Constraints remembered per project (shown on the new-session screen). */
export const PROJECT_CONSTRAINTS: Record<string, string[]> = {
  Alpha_Project: ["LF line endings", "every tunable lives in .env"],
  csvio: [],
};

export function otherSession(s: SessionSummary): Session {
  return {
    summary: s,
    mission: {
      objective: s.title, criteria: [{ id: "c1", label: "tests pass", command: "pytest -q", last: s.status === "done" ? "pass" : "unknown" }],
      plan: { steps: ["Plan", "Do", "Check"], current: s.status === "done" ? 3 : 1 }, now: s.detail ?? "", step: 0, maxSteps: 200,
      costUsd: 0, minutes: 0, maxMinutes: 60, cortex: CORTEXES[0], counts: { decisions: 0, constraints: 0, specialists: 0 },
    },
    turns: [{ kind: "user", id: `${s.id}-t1`, text: s.title }],
    mode: "default", branch: `alpha-code/${s.id}`, worktree: `C:/Users/nateg/.alpha-code/worktrees/${s.id}`, record: [],
  };
}

export const CHANGES: FileChange[] = [
  {
    path: "csvio/tokenizer.py", status: "M", add: 11, del: 3,
    hunks: [
      {
        id: "h1", header: "@@ -41,9 +41,17 @@ class Tokenizer:", state: "pending",
        lines: [
          { t: " ", s: "    def feed(self, chunk: str) -> Iterator[list[str]]:" },
          { t: " ", s: "        for ch in chunk:" },
          { t: "-", s: "            if ch == \"\\n\":" },
          { t: "-", s: "                self.in_quotes = False" },
          { t: "+", s: "            if ch == \"\\n\" and self.in_quotes:" },
          { t: "+", s: "                self.field.append(ch)  # data" },
          { t: "+", s: "                continue" },
          { t: "+", s: "            if ch == \"\\n\":" },
          { t: " ", s: "                yield self._end_row()" },
        ],
      },
      {
        id: "h2", header: "@@ -88,4 +96,7 @@ class Tokenizer:", state: "pending",
        lines: [
          { t: "+", s: "    def _end_row(self) -> list[str]:" },
          { t: "+", s: "        row, self.row = self.row + [self._take()], []" },
          { t: "+", s: "        return row" },
        ],
      },
    ],
  },
  {
    path: "tests/io/test_quoted_newlines.py", status: "A", add: 3, del: 1,
    hunks: [{ id: "h3", header: "@@ -0,0 +1,3 @@", state: "pending", lines: [
      { t: "+", s: "def test_quoted_newline_stays_one_row():" },
      { t: "+", s: "    rows = list(read_csv(io.StringIO('a,\"b\\nc\"\\n')))" },
      { t: "+", s: "    assert rows == [[\"a\", \"b\\nc\"]]" },
    ] }],
  },
];

export const TASKS: BgTask[] = [
  { id: "inv", sessionId: "csv", title: "Investigator \u00b7 where read_csv() is iterated", kind: "subagent", status: "running", keepAwake: true, detail: "qwen3:8b \u00b7 step 6 of 30", tail: ["grep -n read_csv csvio/*.py", "cli.py:41: for row in read_csv(path):"] },
  { id: "bench", sessionId: "csv", title: "Test runner \u00b7 benchmark 200 MB file", kind: "subagent", status: "running", keepAwake: true, detail: "qwen2.5-coder:7b \u00b7 step 3 of 15", tail: ["generating 200 MB fixture\u2026"] },
  { id: "pull", sessionId: "csv", title: "Ollama pull qwen2.5-coder:7b", kind: "download", status: "running", keepAwake: false, detail: "3.1 of 4.7 GB \u00b7 4 min left", tail: [] },
  { id: "watch", sessionId: "csv", title: "Watching tests/io", kind: "watcher", status: "running", keepAwake: false, detail: "reruns on save \u00b7 last pass 2 min ago", tail: ["40 passed in 9.12s"] },
  { id: "sleep", sessionId: "", title: "Sleep: consolidate today", kind: "scheduled", status: "scheduled", keepAwake: false, detail: "tonight at 2:00 \u00b7 3 sessions, 41 entries", when: "2:00", tail: [] },
  { id: "proofrun", sessionId: "", title: "Proof run, 10 trials", kind: "scheduled", status: "scheduled", keepAwake: false, detail: "when the cortex is free", tail: [] },
];

export const AGENTS: AgentGraph = {
  agents: [
    { id: "alpha", role: "Alpha", cortex: "qwen2.5-coder:7b", objective: "Holds the mission. Sent out two questions and reads what comes back.", step: 41, maxSteps: 200, track: [0, 0], state: "running", tools: ["all"] },
    { id: "investigator", role: "Investigator", cortex: "qwen3:8b", objective: "Where else is read_csv() iterated?", step: 6, maxSteps: 30, track: [18, 21], state: "running", spawnedBy: "alpha", tools: ["read", "glob", "grep", "note"] },
    { id: "reviewer", role: "Reviewer", cortex: "queued", objective: "Starts when tests pass: checks the diff against the constraint", step: 0, maxSteps: 20, track: [9, 11], state: "waiting", spawnedBy: "alpha", tools: ["read", "grep", "note"] },
    { id: "runner", role: "Test runner", cortex: "qwen2.5-coder:7b", objective: "Benchmark the buffer on a 200 MB file", step: 3, maxSteps: 15, track: [40, 42], state: "running", spawnedBy: "alpha", tools: ["read", "run_tests", "shell", "note"] },
    { id: "rest-runner", role: "Test runner \u00b7 csvio", cortex: "qwen2.5-coder:7b", objective: "", step: 0, maxSteps: 15, track: [40, 42], state: "resting", tools: [], keeps: "run tests/io first, it takes 9 s", jobs: 3 },
    { id: "rest-inv", role: "Investigator \u00b7 httpx", cortex: "qwen3:8b", objective: "", step: 0, maxSteps: 30, track: [6, 6], state: "resting", tools: [], keeps: "0.28 removed app=; use transport=", jobs: 1 },
    { id: "rest-rev", role: "Reviewer \u00b7 Alpha_Project", cortex: "qwen3:8b", objective: "", step: 0, maxSteps: 20, track: [9, 11], state: "resting", tools: [], keeps: "check git diff --stat for CRLF", jobs: 7 },
  ],
  entries: [
    { id: "r-inv-40", kind: "investigation", text: "read_csv() is iterated lazily in 3 places: cli.py:41, export.py:88, stream.py:12", by: "Investigator", step: 40, status: "unverified", writtenBy: "investigator", readBy: ["alpha"] },
    { id: "r-fail-39", kind: "failure", text: "Buffering whole rows doubled memory on the 200 MB file", by: "Test runner", step: 39, status: "confirmed", writtenBy: "runner", readBy: ["alpha"] },
    { ...DECISION, writtenBy: "alpha", readBy: ["investigator", "runner"] },
    { id: "r-con-1", kind: "constraint", text: "Don't change the public API", by: "Nate", step: 1, status: "reliable", writtenBy: "alpha", readBy: ["reviewer"] },
  ],
};

const builtin = (name: string, perms: string, uses: number, asPredicted: number | null): ToolNode =>
  ({ id: name, name, kind: "builtin", perms, uses, asPredicted, stage: "in-use", history: [], helped: [] });

export const TOOLS: ToolNode[] = [
  builtin("edit", "writes", 412, 0.98), builtin("shell", "asks first", 288, 0.91), builtin("run_tests", "reads", 196, 0.72),
  builtin("screenshot", "asks each time", 31, null), builtin("browser", "asks per site", 54, 0.87),
  ...["read", "glob", "grep", "web_fetch", "todo", "note", "ask_user"].map(n => builtin(n, "reads", 0, null)),
  {
    id: "csv_fuzz", name: "csv_fuzz", kind: "forged", version: "v3", perms: "Read-only \u00b7 runs in the job's worktree \u00b7 no network",
    uses: 3, asPredicted: 0.9, tests: [6, 6], stage: "in-use", note: "Hostile CSV: quoted newlines, BOMs, mixed endings",
    history: [
      { version: "v3", date: "Nov 8", note: "adds BOM and mixed line endings \u00b7 after a surprise in \u201cFlaky test in test_people\u201d" },
      { version: "v2", date: "Oct 30", note: "quoted newlines" },
      { version: "v1", date: "Oct 21", note: "random rows \u00b7 forged in \u201cCSV export\u201d" },
    ],
    createdBy: "CSV export", helped: ["CSV importer: quoted newlines", "Flaky test in test_people", "CSV export"],
  },
  { id: "crlf_guard", name: "crlf_guard", kind: "forged", version: "v1", perms: "reads", uses: 2, asPredicted: 1, tests: [4, 4], stage: "in-use", note: "Fails a commit that rewrites whole files as CRLF", history: [{ version: "v1", date: "Oct 9", note: "after a CRLF rewrite" }], createdBy: "Phase 9 battery", helped: ["saved 2 commits"] },
  { id: "env_sync_check", name: "env_sync_check", kind: "forged", version: "v2", perms: "reads", uses: 7, asPredicted: 0.95, tests: [5, 5], stage: "in-use", note: "Finds Core.config settings missing from .env", history: [{ version: "v2", date: "Oct 18", note: "checks .env.local too" }], createdBy: "Phase 14 fixes", helped: [] },
  { id: "bench_large_file", name: "bench_large_file", kind: "trial", version: "v1", perms: "sandbox only", uses: 0, asPredicted: null, tests: [2, 3], stage: "tested", note: "Forged at step 39 of this job; waiting for you", history: [], createdBy: "CSV importer: quoted newlines", helped: [] },
  { id: "github", name: "GitHub", kind: "plugin", perms: "asks to push", uses: 22, asPredicted: null, stage: "in-use", note: "connector \u00b7 PRs, issues, CI", history: [], helped: [] },
  { id: "aretlyx", name: "Aretlyx", kind: "plugin", perms: "spends credits \u00b7 asks first", uses: 4, asPredicted: null, stage: "in-use", note: "MCP \u00b7 56 tools", history: [], helped: [] },
  { id: "postgres", name: "Postgres", kind: "plugin", perms: "off", uses: 0, asPredicted: null, stage: "retired", note: "plugin \u00b7 unused 30 days", history: [], helped: [] },
];

export const DOWNLOADS: Download[] = [
  { id: "d-qwen", name: "qwen2.5-coder:7b", source: "Ollama", why: "for the Coder specialist", sizeBytes: 4.7e9, doneBytes: 3.1e9, state: "running" },
  { id: "d-bench", name: "pytest-benchmark 5.1.0", source: "PyPI", why: "asked in \u201cCSV importer\u201d", sizeBytes: 1.2e5, doneBytes: 0, state: "asked", sessionId: "csv", url: "https://files.pythonhosted.org/packages/pytest_benchmark-5.1.0-py3-none-any.whl" },
  { id: "d-log", name: "httpx-0.28.1 changelog.md", source: "github.com", why: "read for \u201cUpgrade httpx\u201d", sizeBytes: 3.4e4, doneBytes: 3.4e4, state: "done", sessionId: "httpx" },
];

export const SIDECHAT: SideMessage[] = [
  { role: "user", text: "Why does the tokenizer keep its own buffer instead of using the csv module?" },
  { role: "alpha", text: "Two reasons from this repo: the csv module reads line by line, so a quoted newline arrives in two calls, and `read_csv()` promises to stream, which rules out reading the whole file.", from: "tokenizer.py:12, the docstring of read_csv(), and decision at step 38." },
  { role: "user", text: "ok. how long will the benchmark take?" },
  { role: "alpha", text: "About 40 s once you allow the install. The Test runner has done three of fifteen steps." },
];

export const IDENTITY: Identity = {
  name: "Alpha",
  persona: "A synthetic mind with its own memory, purpose and judgment. It works with you, keeps what it learns, and says when it is unsure.",
  values: ["Say what is true, including what failed", "Ask before anything that widens what it may do", "Keep your words as yours: told is never lived"],
};

export const CONNECTORS: Connector[] = [
  { id: "github", name: "GitHub", kind: "connector", enabled: true, tools: ["prs", "issues", "ci"], perms: "PRs, issues, CI. Pushing always asks." },
  { id: "aretlyx", name: "Aretlyx", kind: "mcp", enabled: true, tools: ["56 tools"], perms: "MCP \u00b7 56 tools. Spends credits; asks first." },
  { id: "postgres", name: "Postgres", kind: "connector", enabled: false, tools: ["query"], perms: "Read-only queries against a URL you give." },
  { id: "run-proof", name: "run-proof", kind: "skill", enabled: true, tools: [], perms: "Proof run with McNemar and evidence", note: "yours" },
  { id: "commit-lf", name: "commit-lf", kind: "skill", enabled: true, tools: [], perms: "Commit with LF and a diff --stat check", note: "forged by Alpha" },
  { id: "memory-soak", name: "memory-soak", kind: "skill", enabled: true, tools: [], perms: "90-day memory soak, no model", note: "yours" },
  { id: "release-notes", name: "release-notes", kind: "skill", enabled: false, tools: [], perms: "Draft notes from merged PRs", note: "off" },
];

/** Settings defaults. Task 15's schema adds every row of the six Settings boards. */
export function settingsDefaults(): Settings {
  return {
    "code.defaultCortex": "qwen2.5-coder:7b",
    "code.routeSpecialists": true,
    "code.thinking": false,
    "voice.default": "af_heart",
    "voice.speed": "1.0",
    "voice.autoRead": false,
    "updates.auto": false,
    "voice.language": "",
    "code.permissionMode": "default",
    "code.worktree": true,
    "code.fullAccessHome": true,
    "code.anywhere": true,
    "code.branchPrefix": "alpha-code",
    "code.budgets": ["200 steps", "60 min", "$0.50"],
    "code.autoArchive": true,
    "code.allowedCommands": ["pytest", "ruff check", "git status", "git diff", "python -m Core.config sync"],
    "code.alwaysAsk": ["pip install", "git push", "rm -r", "anything touching state/"],
    "code.shell": "powershell",
    "code.allowedSites": ["localhost", "docs.python.org", "github.com"],
    "code.keepCookies": "session",
    "code.prAuto": false,
    "code.prDraft": true,
    "code.allowBypass": false,
    "code.frontier": true,
    "code.remoteControl": false,
    "alpha.tokens": ["This phone"],
    "bridge.awakeOnBattery": false,
    "notify.needsMe": true,
    "notify.jobDone": true,
    "notify.testFails": true,
    "notify.toolReview": true,
    "notify.surprise": false,
    "notify.morning": true,
    "notify.os": true,
    "notify.sound": "Soft chime",
    "notify.badge": true,
    "notify.onlyAway": false,
    "notify.quietHours": ["23:00", "07:00"],
    "capabilities.browser": "ask",
    "bridge.screenshots": "ask",
    "bridge.readHardware": true,
    "bridge.keepAwake": true,
    "capabilities.downloads": "ask",
    "capabilities.computerUse": false,
    "capabilities.internetInFiles": false,
    "capabilities.downloadSites": ["pypi.org", "huggingface.co", "ollama.com"],
    "capabilities.specialists": true,
    "capabilities.maxSpecialists": 3,
    "capabilities.forge": true,
    "capabilities.webLearning": true,
    "capabilities.sleep": true,
    "alpha.instructions": "Keep reports terse: what changed and what failed. Don't narrate between steps.\nEvery tunable goes in .env through Core.config.setting. LF line endings.",
    "alpha.remember": true,
    "alpha.memoryScope": "account",
    "alpha.sleepAt": "2:00",
  };
}

export const PLUGINS = [
  { id: "test-first", name: "Test first", description: "Write the failing test before the fix; never weaken a test to pass.", skills: ["test-first"], servers: [] as string[] },
  { id: "fetch", name: "Web fetch (MCP)", description: "The reference MCP fetch server. Needs uv.", skills: [] as string[], servers: ["Fetch"] },
];

export function systemInfo(beat: number): import("../src/contract/types").SystemInfo {
  const w = (n: number) => Math.round(50 + 30 * Math.sin((beat + n) / 3));
  return {
    host: "Legion", os: "Windows 11 (10.0.26300)", uptimeS: 308056, lanIp: "192.168.0.168", at: Date.now() / 1000,
    cpu: { name: "AMD Ryzen 7 7735HS with Radeon Graphics", cores: 16, percent: w(0) },
    memory: { totalMb: 15557, usedMb: 9000 + w(1) * 40, commitMb: 20000, commitLimitMb: 54299 },
    gpus: [{ name: "NVIDIA GeForce RTX 4060 Laptop GPU", vramMb: 8188, usedMb: 5614, util: w(2), tempC: 52, watts: 38.5, driver: "610.88",
      apps: [{ pid: 4120, name: "llama-server.exe", memMb: 5200 }] }],
    disks: [{ mount: "C:\\", totalMb: 486108, freeMb: 45442 }, { mount: "D:\\", totalMb: 476938, freeMb: 57932 }],
    power: { pluggedIn: true, percent: 100, minutesLeft: null, saver: false },
    processes: [{ name: "llama-server.exe", memMb: 1900, count: 1 }, { name: "msedge.exe", memMb: 1200, count: 14 }, { name: "python.exe", memMb: 640, count: 2 }],
    alphaMb: 410,
    toolchain: [{ name: "python", version: "3.11.0", path: "" }, { name: "git", version: "2.52.0", path: "" }, { name: "node", version: "24.12.0", path: "" }],
    cortexes: [{ id: "llama-server", label: "llama-server (local)", url: "http://192.168.0.168:8080", up: true }, { id: "lmstudio", label: "LM Studio (local)", url: "http://127.0.0.1:1234/v1", up: false }],
    alpha: { home: "C:/Users/nateg/AppData/Local/alpha_code", homeMb: 212, sessions: 6, running: 1, memories: 320, lessons: 7, remote: false },
  };
}

export const SLEEP: import("../src/contract/types").SleepReport = {
  at: 1794358800, slept: true, pruned: 14, merged: 3,
  before: { entities: 412, relations: 1880, observations: 961 }, after: { entities: 409, relations: 1866, observations: 961 },
};
export function mindState(slept: import("../src/contract/types").SleepReport | null): import("../src/contract/types").MindState {
  return {
    ready: true, loading: false, error: "", feeling: "content", valence: 0.32, arousal: 0.41, mood: 0.18,
    concepts: 409, links: 1866, memories: 961, bySource: { lived: 610, told: 214, read: 137 }, avgSurprise: 0.27,
    goal: "Leave the tests green and the change reviewed", nextAction: "code_task",
    cycles: [
      { at: 1794356000, objective: "CSV importer: quoted newlines", action: "code_task", outcome: "review_pending", surprise: 0.22, rpe: 0.4, feeling: "content" },
      { at: 1794349000, objective: "Upgrade httpx to 0.28", action: "code_task", outcome: "code_task_failed", surprise: 0.71, rpe: -0.5, feeling: "tense" },
    ],
    lastSleep: slept, sleepOn: true, sleepAt: "2:00",
  };
}
export const PROJECTS: import("../src/contract/types").ProjectInfo[] = [
  { path: "C:/code/csvio", name: "csvio", sessions: 3, running: 1, waiting: 0, lastActive: 1794350000, branch: "main", dirty: 2, lastCommit: "Quote newlines · 2 hours ago",
    worktrees: [{ sessionId: "csv", path: "C:/alpha/worktrees/csv", exists: true, stale: false, title: "CSV importer: quoted newlines" },
      { sessionId: "old", path: "C:/alpha/worktrees/old", exists: true, stale: true, title: "Old refactor" }] },
  { path: "C:/code/httpx", name: "httpx", sessions: 2, running: 0, waiting: 1, lastActive: 1794340000, branch: "retry", dirty: 0, lastCommit: "Retry budget · yesterday", worktrees: [] },
];

// ---- the model runner ---------------------------------------------------------------------------------
const RUN: RunSettings = { context: 8192, gpuLayers: "auto", threads: 0, batch: 2048, ubatch: 512, flashAttn: "auto", cacheK: "f16", cacheV: "f16",
  parallel: 1, port: 8080, loadMode: "auto", fit: true, temperature: null, reasoning: "deepseek", vision: true, extra: "" };
export const runDefaults = (): RunSettings => ({ ...RUN });
export const HOME_MODELS = "C:/Users/nateg/AppData/Roaming/com.alpha.code/alpha_code/models";
const REPO = "C:/Users/nateg/Documents/Alpha_Project/models";
export const LOCAL_MODELS: LocalModel[] = [
  { path: `${REPO}/Qwen3.5-9B-Q4_K_M.gguf`, file: "Qwen3.5-9B-Q4_K_M.gguf", name: "Qwen3.5-9B", folder: REPO, sizeMb: 5420, arch: "qwen35",
    params: "9B", quant: "Q4_K_M", layers: 32, trainedContext: 262144, experts: 0, vision: false, own: false, kvMbPer1k: 128, settings: { ...RUN } },
  { path: `${REPO}/DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf`, file: "DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf", name: "Deepseek-R1-Distill-Llama-8B",
    folder: REPO, sizeMb: 4693, arch: "llama", params: "8B", quant: "Q4_K_M", layers: 32, trainedContext: 131072, experts: 0, vision: false,
    own: false, kvMbPer1k: 128, settings: { ...RUN } },
];
export const MODEL_FOLDERS: ModelFolder[] = [
  { path: HOME_MODELS, builtin: true, exists: true, own: true },
  { path: REPO, builtin: true, exists: true, own: false },
  { path: "C:/Users/nateg/.lmstudio/models", builtin: true, exists: false, own: false },
];
export const HF_REPOS: HfRepo[] = [
  { repo: "unsloth/Qwen3.5-9B-GGUF", downloads: 912000, likes: 410, updated: "2026-10-02", vision: true, params: "9B", task: "image-text-to-text" },
  { repo: "bartowski/Llama-3.3-8B-Instruct-GGUF", downloads: 388000, likes: 220, updated: "2026-09-12", params: "8B", task: "text-generation" },
];
export const HF_CARD: HfCard = {
  repo: "", author: "unsloth", license: "apache-2.0", gated: false, downloads: 912000, likes: 410, updated: "2026-10-02",
  task: "image-text-to-text", tags: ["gguf", "qwen"], arch: "qwen35", context: 262144, paramsB: 9.2, base: "Qwen/Qwen3.5-9B",
  readme: "# A nine-billion parameter model\nGood at **code** and *reasoning*; reads images with its [projector](mmproj-F16.gguf).\n\n<img src=\"banner.png\" alt=\"Qwen banner\" width=\"400\"/>\n\n## Quick start\n\n```bash\nllama-server -m Qwen3.5-9B-Q4_K_M.gguf --mmproj mmproj-F16.gguf -c 32768\n```\n\n## Benchmarks\n\n| Benchmark | Score |\n|:--|--:|\n| HumanEval | 84.1 |\n| MMLU | 79.3 |\n\n> Use a temperature of 0.6 for thinking mode.\n\n- Runs on 8 GB GPUs at Q4\n- 262k trained context\n  - 32k is a good default\n", url: "",
};
export const HF_FILES: HfFile[] = [
  { file: "Qwen3.5-9B-Q4_K_M.gguf", sizeMb: 5420, parts: ["Qwen3.5-9B-Q4_K_M.gguf"], quant: "Q4_K_M", mmproj: false, best: true },
  { file: "Qwen3.5-9B-Q8_0.gguf", sizeMb: 9100, parts: ["Qwen3.5-9B-Q8_0.gguf"], quant: "Q8_0", mmproj: false },
  { file: "mmproj-F16.gguf", sizeMb: 880, parts: ["mmproj-F16.gguf"], quant: "F16", mmproj: true },
];

export const ENV_ITEMS: EnvItem[] = [
  { key: "HERZIAN_RUN_CONTEXT", doc: "Context length a model runs with unless its settings say otherwise.", group: "Herzian Code · server", module: "herzian.server.runner",
    type: "int", default: "8192", value: "8192", source: "default", secret: false, set: null },
  { key: "HERZIAN_HF_VERIFY", doc: "Check each downloaded model against Hugging Face's SHA-256 before using it.", group: "Herzian Code · server", module: "herzian.server.store",
    type: "bool", default: "true", value: "true", source: "default", secret: false, set: null },
  { key: "ALPHA_LLM_TEMPERATURE", doc: "Sampling temperature of the cortex.", group: "Core", module: "Core.llm",
    type: "float", default: "0.7", value: "0.6", source: ".env", secret: false, set: null },
  { key: "ALPHA_LLM_API_KEY", doc: "Key for a remote cortex.", group: "Core", module: "Core.llm",
    type: "str", default: "", value: "", source: "this machine", secret: true, set: true },
];
export const DEV_STATUS: DevStatus = {
  running: false, error: "", since: null,
  config: { enabled: false, lan: false, port: 7850, requireKey: true, webui: false, domain: "", cors: "*", remember: true, rate: 120 },
  local: "http://127.0.0.1:7850", lan: [], domain: "", tunnel: "", tunnelError: "", tunnelAvailable: true, passcode: false, keys: [],
  model: "Qwen3.5-9B-Q4_K_M", requests: 0,
};
