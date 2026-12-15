import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  clearScreen: false,
  server: { port: 1430, strictPort: true, host: "localhost", watch: { ignored: ["**/src-tauri/**"] } },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    globals: true,
    include: ["src/**/*.test.{ts,tsx}", "mock/**/*.test.{ts,tsx}"],
    // Node 25+ has its own localStorage, which shadows jsdom's and breaks every persistence test.
    poolOptions: { forks: { execArgv: ["--no-experimental-webstorage"] }, threads: { execArgv: ["--no-experimental-webstorage"] } },
  },
});
