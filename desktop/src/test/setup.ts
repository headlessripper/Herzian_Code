import "@testing-library/jest-dom/vitest";

// The mock backend answers asynchronously, so store updates land outside act(); the tests wait for
// their effects with findBy/waitFor. Drop only that warning; every other console error still shows.
const error = console.error;
console.error = (...args: unknown[]) => {
  if (typeof args[0] === "string" && args[0].includes("not wrapped in act(")) return;
  error(...args);
};
