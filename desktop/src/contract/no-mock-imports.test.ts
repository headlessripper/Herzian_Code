import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// The UI never lies: app code gets data only through the contract, never from mock/.
const SRC = join(__dirname, "..");
const IMPORTS_MOCK = /from\s+["'][^"']*mock\//;

export function offenders(root: string): string[] {
  return (readdirSync(root, { recursive: true }) as string[])
    .filter(f => /\.(ts|tsx)$/.test(f) && !/\.test\.(ts|tsx)$/.test(f))
    .filter(f => IMPORTS_MOCK.test(readFileSync(join(root, f), "utf8")));
}

test("no app file imports the mock backend", () => {
  expect(offenders(SRC)).toEqual([]);
});
