import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// GitHub Pages serves from https://<user>.github.io/<repo>/, so assets must be
// requested from that sub-path. Netlify and local dev serve from the root.
// Set BASE_PATH=/MPLAD-SHIELD/ when building for Pages.
export default defineConfig({
  base: process.env.BASE_PATH ?? "/",
  plugins: [react()],
  server: { port: 5173, open: true },
});
