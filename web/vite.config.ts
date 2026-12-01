import babel from "@rolldown/plugin-babel";
import tailwindcss from "@tailwindcss/vite";
import { tanstackRouter } from "@tanstack/router-plugin/vite";
import react, { reactCompilerPreset } from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The server listens on 127.0.0.1:8600 and accepts only the hosts 127.0.0.1 and localhost,
// so the proxy rewrites the Host header to the target's.
const API_ORIGIN = "http://127.0.0.1:8600";

export default defineConfig({
  plugins: [
    tanstackRouter({ target: "react", autoCodeSplitting: true }),
    react(),
    babel({ presets: [reactCompilerPreset()] }),
    tailwindcss(),
  ],
  build: {
    // Keep the licence comments of bundled packages (the file names in them also tell which
    // runtimes were bundled, such as React's compiler runtime).
    rolldownOptions: { output: { comments: { legal: true } } },
  },
  server: {
    proxy: {
      "/api": { target: API_ORIGIN, changeOrigin: true },
    },
  },
  test: {
    environment: "jsdom",
    globals: false,
    setupFiles: ["./src/test-setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
