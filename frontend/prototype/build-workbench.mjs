// From frontend, run node prototype/build-workbench.mjs to create an offline preview.
import { build } from "esbuild";
import { writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const { outputFiles } = await build({
  absWorkingDir: fileURLToPath(new URL(".", import.meta.url)),
  entryPoints: ["workbench.jsx"],
  outfile: "workbench.js",
  bundle: true,
  write: false,
  minify: true,
  jsx: "automatic",
  define: { "process.env.NODE_ENV": '"production"' },
});
const asset = ext => outputFiles.find(file => file.path.endsWith(ext)).text;
await writeFile(new URL("../workbench-preview.html", import.meta.url), `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Workbench · VirtHouse UI preview</title>
<style>${asset(".css")}</style></head>
<body><div id="root"></div><script>${asset(".js")}</script></body></html>`);
