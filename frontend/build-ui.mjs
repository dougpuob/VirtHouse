import * as esbuild from "esbuild";
import { createHash } from "node:crypto";
import { readFile, realpath, writeFile } from "node:fs/promises";
import { hostname } from "node:os";

// Older services can serve a rebuilt UI while VMs are running. Only a build
// beside the backend has a local helper. Never use the staging directory.
const vfioPath = await realpath("../backend/virthouse/host/vfio.py").catch(error => {
  if (error.code === "ENOENT") return null;
  throw error;
});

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
  define: {
    "process.env.NODE_ENV": '"production"',
    __VH_LOCAL_VFIO__: JSON.stringify(vfioPath && { host: hostname(), path: vfioPath }),
  },
});

const original = await readFile("index.html", "utf8");
let html = original;
for (const ext of ["js", "css"]) {
  const asset = `assets/app.${ext}`;
  const version = createHash("sha256").update(await readFile(asset)).digest("hex").slice(0, 12);
  html = html.replace(new RegExp(`/ui/assets/app\\.${ext}(?:\\?v=[\\w-]+)?`), `/ui/${asset}?v=${version}`);
}
if (html !== original) await writeFile("index.html", html);
