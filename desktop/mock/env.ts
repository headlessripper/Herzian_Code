// The mock server's tunables, from desktop/.env (code defaults here).
import { readFileSync } from "node:fs";
import { join } from "node:path";

function fromDotEnv(key: string): string | undefined {
  try {
    const text = readFileSync(join(import.meta.dirname, "..", ".env"), "utf8");
    const m = new RegExp(`^${key}=(.*)$`, "m").exec(text);
    return m?.[1].trim();
  } catch {
    return undefined;
  }
}

const num = (v: string | undefined, d: number) => (v && Number.isFinite(Number(v)) ? Number(v) : d);

export const mockEnv = {
  PORT: num(process.env.ALPHA_CODE_MOCK_PORT ?? fromDotEnv("ALPHA_CODE_MOCK_PORT"), 7841),
};
