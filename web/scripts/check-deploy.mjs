/**
 * Verifies a build is actually deployable before you upload it.
 *
 * The dashboard fetches its data as static files. If the payloads are absent
 * from dist/ the site loads, renders its shell, and then shows "Could not load
 * scored.json" — which looks like a broken app rather than a missing file.
 */
import { existsSync, statSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const dist = resolve(dirname(fileURLToPath(import.meta.url)), "../dist");
const required = ["index.html", "scored.json", "work_details.json", "_redirects"];

let ok = true;
for (const name of required) {
  const path = resolve(dist, name);
  if (existsSync(path)) {
    console.log(`  OK       ${name} (${(statSync(path).size / 1048576).toFixed(2)} MB)`);
  } else {
    console.error(`  MISSING  ${name}`);
    ok = false;
  }
}
if (!ok) {
  console.error(
    "\nRun `npm run sync` to copy engine output into web/public/, then rebuild."
  );
  process.exit(1);
}
console.log("\ndist/ is deployable.");
