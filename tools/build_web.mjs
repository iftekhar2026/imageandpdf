import { build } from "esbuild";
await build({
  entryPoints: ["web_src/bg.js"],
  bundle: true,
  format: "iife",
  minify: true,
  target: "chrome100",
  outfile: "app/web/bg.bundle.js",
  logLevel: "info",
});
