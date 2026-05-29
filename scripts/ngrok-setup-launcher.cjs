/**
 * npm run ngrok:setup — launch PowerShell even when `powershell` is not on PATH for cmd.exe.
 */
const { spawnSync } = require("child_process");
const path = require("path");
const fs = require("fs");

const ps1 = path.join(__dirname, "ngrok-setup.ps1");
const systemRoot = process.env.SystemRoot || "C:\\Windows";
const psFull = path.join(
  systemRoot,
  "System32",
  "WindowsPowerShell",
  "v1.0",
  "powershell.exe",
);

const args = [
  "-NoProfile",
  "-ExecutionPolicy",
  "Bypass",
  "-File",
  ps1,
];

const candidates = [
  fs.existsSync(psFull) ? psFull : null,
  "powershell.exe",
  "pwsh.exe",
].filter(Boolean);

for (const exe of candidates) {
  const r = spawnSync(exe, args, {
    stdio: "inherit",
    windowsHide: false,
    env: process.env,
  });
  if (r.error) {
    if (r.error.code === "ENOENT") continue;
    console.error(r.error.message);
    process.exit(1);
  }
  process.exit(r.status === null ? 1 : r.status);
}

console.error("PowerShell was not found.");
console.error(`Try running manually:\n  "${psFull}" -ExecutionPolicy Bypass -File "${ps1}"`);
process.exit(1);
