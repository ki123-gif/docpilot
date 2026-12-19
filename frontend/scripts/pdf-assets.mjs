// Serve the worker, CMaps and fonts from this deployment. No third-party PDF requests.
import { cpSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { createRequire } from "node:module";

const root = dirname(createRequire(import.meta.url).resolve("pdfjs-dist/package.json"));
const dest = "public/pdf-assets";
mkdirSync(dest, { recursive: true });
for (const name of ["cmaps", "standard_fonts", "wasm", "iccs", "LICENSE"]) {
  cpSync(join(root, name), join(dest, name), { recursive: true });
}
cpSync(join(root, "build/pdf.worker.min.mjs"), join(dest, "pdf.worker.min.mjs"));
