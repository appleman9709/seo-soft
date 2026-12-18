import { fileURLToPath } from "node:url";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants.js";
import { getWebConfig } from "./src/lib/config.ts";

getWebConfig();

/** @param {string} phase @returns {import('next').NextConfig} */
export default function nextConfig(phase) {
  return {
    logging: { incomingRequests: { ignore: [/^\/oauth\/gsc\/callback/, /^\/projects\/[^/]+\/overview/] } },
    poweredByHeader: false,
    turbopack: { root: fileURLToPath(new URL("../..", import.meta.url)) },
    // Next emits global route aliases separately for dev/build. Never include both.
    typescript: {
      tsconfigPath: phase === PHASE_DEVELOPMENT_SERVER ? "tsconfig.dev.json" : "tsconfig.json",
    },
  };
}

