// Kenari Planner dashboard (Nuxt 4, single-page app). The FastAPI backend (planner.web) serves the JSON API and, in
// production, the generated files in .output/public. In development `npm run dev` proxies /api to the backend.
const backend = process.env.KENARI_API || "http://127.0.0.1:8100";

export default defineNuxtConfig({
  compatibilityDate: "2026-12-01",
  ssr: false,                       // planner data is live and private: render in the browser only
  spaLoadingTemplate: false,        // no inline loading page (keeps the strict Content-Security-Policy simple)
  devtools: { enabled: false },
  telemetry: false,
  css: ["~/assets/css/main.css"],
  app: {
    head: {
      htmlAttrs: { lang: "en" },
      title: "Kenari Planner · Intelligent Manufacturing Control Tower",
      meta: [{ name: "viewport", content: "width=device-width, initial-scale=1" }],
      link: [{ rel: "icon", type: "image/svg+xml", href: "/favicon.svg" }],
    },
  },
  nitro: {
    devProxy: { "/api": { target: `${backend}/api`, changeOrigin: true } },
  },
});
