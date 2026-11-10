import { mkdtempSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// The UI never lies: app code gets data only through the contract, never from mock/.
// Tests may use the mock; so may the dev-only in-process switch (?mock=inproc).
const SRC = join(__dirname, "..");
const IMPORTS_MOCK = /from\s+["'][^"']*mock\//;
const ALLOWED = new Set(["dev/inproc.ts"]);

function offenders(root: string): string[] {
  return (readdirSync(root, { recursive: true }) as string[])
    .map(f => f.split("\\").join("/"))
    .filter(f => /\.(ts|tsx)$/.test(f) && !/\.test\.(ts|tsx)$/.test(f) && !f.startsWith("test/") && !ALLOWED.has(f))
    .filter(f => IMPORTS_MOCK.test(readFileSync(join(root, f), "utf8")));
}

test("no app file imports the mock backend", () => {
  expect(offenders(SRC)).toEqual([]);
});

test("the check catches an app file that does", () => {
  const dir = mkdtempSync(join(tmpdir(), "nomock-"));
  mkdirSync(join(dir, "panes"));
  writeFileSync(join(dir, "panes", "Bad.tsx"), 'import { CHANGES } from "../../mock/scenario";\n');
  writeFileSync(join(dir, "panes", "Ok.test.tsx"), 'import { x } from "../../mock/backend";\n');
  expect(offenders(dir)).toEqual(["panes/Bad.tsx"]);
});
