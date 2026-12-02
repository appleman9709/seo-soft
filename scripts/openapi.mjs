// One offline schema -> types pipeline; check mode never overwrites tracked outputs.
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const checking = process.argv[2] === "--check";
if (process.argv.length > 3 || (process.argv[2] !== undefined && !checking)) {
  console.error("OPENAPI_ARGUMENT_INVALID");
  process.exit(1);
}
function run(command, args) {
  const result = spawnSync(command, args, { stdio: "inherit", shell: false });
  if (result.error || result.status !== 0) throw new Error("OPENAPI_COMMAND_FAILED");
}
const directory = mkdtempSync(join(tmpdir(), "seo-optimus-openapi-"));
try {
  run("uv", ["run", "--locked", "--all-packages", "python", "scripts/export_openapi.py", ...(checking ? ["--check"] : [])]);
  const output = checking ? join(directory, "schema.ts") : "packages/contracts/src/schema.ts";
  run("pnpm", ["--filter", "@seo-optimus/openapi-codegen", "exec", "openapi-typescript", "../../packages/contracts/schemas/openapi.json", "--output", checking ? output : "../../packages/contracts/src/schema.ts", "--alphabetize"]);
  if (checking && readFileSync(output, "utf8") !== readFileSync("packages/contracts/src/schema.ts", "utf8")) {
    throw new Error("OPENAPI_CLIENT_DRIFT");
  }
  console.log(checking ? "OPENAPI_AND_CLIENT_CURRENT" : "OPENAPI_AND_CLIENT_GENERATED");
} catch (error) {
  console.error(error instanceof Error ? error.message : "OPENAPI_GENERATION_FAILED");
  process.exitCode = 1;
} finally {
  rmSync(directory, { recursive: true, force: true });
}
