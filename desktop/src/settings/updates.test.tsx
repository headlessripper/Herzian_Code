import { expect, test } from "vitest";
import { newer } from "./tabs/Updates";

test("versions compare by their numbers", () => {
  expect(newer("0.3.5", "0.3.4")).toBe(true);
  expect(newer("0.10.0", "0.9.9")).toBe(true);
  expect(newer("v0.3.4", "0.3.4")).toBe(false);
  expect(newer("0.3.4", "0.3.10")).toBe(false);
});
