import type { ChildProcess } from "node:child_process";
import fs from "node:fs";
import type http from "node:http";

export default async function globalTeardown(): Promise<void> {
  const server = (globalThis as Record<string, unknown>).__PW_SERVER__ as
    | http.Server
    | undefined;
  if (server) {
    server.close();
  }
  const procs = (globalThis as Record<string, unknown>).__PW_PROCS__ as
    | ChildProcess[]
    | undefined;
  if (procs) {
    for (const p of procs) {
      try {
        p.kill();
      } catch {
        // ignore
      }
    }
  }
  const tempDir = process.env.PW_TEMP_DIR;
  if (tempDir && fs.existsSync(tempDir)) {
    try {
      fs.rmSync(tempDir, { recursive: true, force: true });
    } catch {
      // ignore locked temp file on Windows
    }
  }
}
