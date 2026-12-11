import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// frontend/.env is read here; VITE_* values also reach the browser code.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd());
  return {
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        "@": path.resolve(__dirname, "./src"),
        "@shared": path.resolve(__dirname, "../shared"),
      },
    },
    server: {
      port: 5173,
      fs: { allow: [".."] },
      // In dev the browser calls /api on Vite, which forwards to the backend.
      proxy: { "/api": env.VITE_DEV_PROXY || "http://127.0.0.1:8000" },
    },
  };
});
