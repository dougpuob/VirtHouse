import * as esbuild from "esbuild";
import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";

await esbuild.build({
  entryPoints: ["src/main.jsx"],
  bundle: true,
  outfile: "assets/app.js",
  format: "iife",
  platform: "browser",
  jsx: "automatic",
  target: ["es2020"],
  minify: true,
  legalComments: "none",
  define: { "process.env.NODE_ENV": '"production"' },
});

const original = await readFile("index.html", "utf8");
let html = original;
for (const ext of ["js", "css"]) {
  const asset = `assets/app.${ext}`;
  const version = createHash("sha256").update(await readFile(asset)).digest("hex").slice(0, 12);
  html = html.replace(new RegExp(`/ui/assets/app\\.${ext}(?:\\?v=[\\w-]+)?`), `/ui/${asset}?v=${version}`);
}
if (html !== original) await writeFile("index.html", html);
