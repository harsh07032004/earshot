import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  base: "./",
  plugins: [react() as never],
  server: { port: 5173 },
  test: { environment: "jsdom", globals: true },
});
