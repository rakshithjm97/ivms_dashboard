/**
 * Launch ngrok in a way that's tolerant of legacy extra args.
 *
 * Examples:
 *   npm run ngrok
 *   npm run ngrok -- 3000
 *   npm run ngrok httpd     (legacy typo; safely ignored)
 */
const { spawnSync } = require("child_process");

const rawArgs = process.argv.slice(2);

// Ignore a common accidental extra token from older command habits.
const filteredArgs = rawArgs.filter((arg) => arg.toLowerCase() !== "httpd");

// Allow custom target via args; fallback to frontend dev server.
const target = filteredArgs.length > 0 ? filteredArgs[0] : "http://127.0.0.1:3000";

const args = ["http", target];

const result = spawnSync("ngrok", args, {
  stdio: "inherit",
  windowsHide: false,
  env: process.env,
});

if (result.error) {
  if (result.error.code === "ENOENT") {
    console.error("ngrok was not found on PATH.");
    console.error("Install from https://ngrok.com/download or run: winget install ngrok.ngrok");
    process.exit(1);
  }
  console.error(result.error.message);
  process.exit(1);
}

process.exit(result.status === null ? 1 : result.status);
