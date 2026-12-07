import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// During development the API runs on :8000; Vite forwards /api calls to it.
export default defineConfig({
  plugins: [react()],
  // Relative paths, so the same build works at the server's root and at github.io/<repo>/
  base: "./",
  // Plotly (about 4.8 MB) is its own chunk and is loaded only when the first chart is drawn.
  build: { chunkSizeWarningLimit: 5000 },
  server: { port: 5173, proxy: { "/api": "http://localhost:8000" } },
});
