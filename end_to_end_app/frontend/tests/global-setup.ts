import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const MIME_TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".json": "application/json",
};

async function waitForUrl(url: string, timeoutMs = 20_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

function startStaticSpaServer(distDir: string, port: number): Promise<http.Server> {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const reqPath = (req.url ?? "/").split("?")[0];
      const safePath = path.normalize(reqPath).replace(/^(\.\.[/\\])+/, "");
      let filePath = path.join(distDir, safePath === "/" ? "index.html" : safePath);
      if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        filePath = path.join(distDir, "index.html");
      }
      const ext = path.extname(filePath);
      res.writeHead(200, { "Content-Type": MIME_TYPES[ext] ?? "application/octet-stream" });
      fs.createReadStream(filePath).pipe(res);
    });
    server.listen(port, "127.0.0.1", () => resolve(server));
  });
}

export default async function globalSetup(): Promise<void> {
  const frontendDir = path.resolve(__dirname, "..");
  const appRoot = path.resolve(frontendDir, "..");
  const backendDir = path.join(appRoot, "backend");
  const pythonExe = path.join(appRoot, ".venv", "Scripts", "python.exe");
  const alembicExe = path.join(appRoot, ".venv", "Scripts", "alembic.exe");

  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), "jatayuu-pw-"));
  const dbPath = path.join(tempDir, "pw_test.db").replace(/\\/g, "/");
  const dbUrl = `sqlite:///${dbPath}`;
  const outDir = path.join(tempDir, "dist");

  const testSecret = crypto.randomBytes(24).toString("hex");
  const adminEmail = `pw.admin.${crypto.randomBytes(3).toString("hex")}@jatayuu.org`;
  const adminPassword = `Adm!${crypto.randomBytes(8).toString("hex")}`;
  const staffEmail = `pw.clin.${crypto.randomBytes(3).toString("hex")}@hospital.org`;
  const staffPassword = `Cln!${crypto.randomBytes(8).toString("hex")}`;

  process.env.PW_TEMP_DIR = tempDir;
  process.env.PW_ADMIN_EMAIL = adminEmail;
  process.env.PW_ADMIN_PASSWORD = adminPassword;
  process.env.PW_STAFF_EMAIL = staffEmail;
  process.env.PW_STAFF_PASSWORD = staffPassword;

  const backendEnv = {
    ...process.env,
    DATABASE_URL: dbUrl,
    SECRET_KEY: testSecret,
    ALLOWED_ORIGINS: "http://127.0.0.1:5175",
  };

  execFileSync(alembicExe, ["upgrade", "head"], {
    cwd: backendDir,
    env: backendEnv,
    stdio: "ignore",
  });

  const provisionScript = [
    "import os",
    "from datetime import datetime, timezone",
    "from app.database.session import create_db_engine, create_session_factory, session_scope",
    "from app.cli.create_admin import provision_admin",
    "from app.core.security import hash_password",
    "from app.models.entities import User",
    "eng = create_db_engine()",
    "fac = create_session_factory(eng)",
    "with session_scope(fac) as s:",
    "    provision_admin(s, email=os.environ['PW_ADMIN_EMAIL'], display_name='PW Admin', password=os.environ['PW_ADMIN_PASSWORD'])",
    "    s.add(User(email=os.environ['PW_STAFF_EMAIL'], display_name='PW Clinician', password_hash=hash_password(os.environ['PW_STAFF_PASSWORD']), role='CLINICAL_STAFF', account_status='APPROVED', approved_at=datetime.now(timezone.utc)))",
    "eng.dispose()",
  ].join("\n");

  execFileSync(pythonExe, ["-c", provisionScript], {
    cwd: backendDir,
    env: backendEnv,
    stdio: "ignore",
  });

  const viteBin = path.join(frontendDir, "node_modules", "vite", "bin", "vite.js");
  execFileSync(process.execPath, [viteBin, "build", "--outDir", outDir], {
    cwd: frontendDir,
    env: { ...process.env, VITE_API_BASE_URL: "http://127.0.0.1:8015" },
    stdio: "ignore",
  });

  const backendProc: ChildProcess = spawn(
    pythonExe,
    ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8015"],
    { cwd: backendDir, env: backendEnv, stdio: "ignore" }
  );

  const staticServer = await startStaticSpaServer(outDir, 5175);

  (globalThis as Record<string, unknown>).__PW_PROCS__ = [backendProc];
  (globalThis as Record<string, unknown>).__PW_SERVER__ = staticServer;

  await waitForUrl("http://127.0.0.1:8015/api/v1/health");
  await waitForUrl("http://127.0.0.1:5175/");
}
