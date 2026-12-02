import { spawn } from "node:child_process";
import { ConfigurationError, getWebConfig } from "./src/lib/config.ts";

try {
  const config = getWebConfig();
  const command = process.argv[2];
  if (command !== "dev" && command !== "start") throw new ConfigurationError();
  const child = spawn("next", [command, "--hostname", "127.0.0.1", "--port", String(config.webPort)], {
    stdio: "inherit", env: { ...process.env, NEXT_TELEMETRY_DISABLED: "1" },
  });
  for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => { child.kill(signal); });
  child.on("error", () => { console.error("WEB_START_FAILED"); process.exitCode = 1; });
  child.on("exit", (code) => { process.exitCode = code ?? 1; });
} catch {
  console.error("CONFIG_INVALID (values withheld)");
  process.exitCode = 1;
}
