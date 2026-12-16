import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "QR_SKLAD_");
  return {
    plugins: [react()],
    server: {
      host: "127.0.0.1",
      port: 5173,
      strictPort: true,
      proxy: {
        "/v1": {
          target: env.QR_SKLAD_API_PROXY_TARGET || "http://127.0.0.1:8000",
          changeOrigin: true
        }
      }
    },
    build: {
      sourcemap: false,
      outDir: "dist",
      emptyOutDir: true
    }
  };
});
