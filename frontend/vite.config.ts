import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const backend = "http://127.0.0.1:8083";
const proxied = ["/api", "/billing", "/confirm", "/auth/social", "/static/assets"];

// Сборка попадает в static/app: Python-сервер отдаёт её как есть, Node на сервере не нужен.
export default defineConfig({
  base: "/static/app/",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: { outDir: "../static/app", emptyOutDir: true, assetsDir: "assets", modulePreload: { polyfill: false } },
  server: { proxy: Object.fromEntries(proxied.map((path) => [path, backend])) },
});
