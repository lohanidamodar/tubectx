#!/usr/bin/env node
// Runs the tubectx program for this computer. The first run downloads it from the GitHub release
// with the same version, and checks it against the checksums published in this package.
// There is no install script, so it also works where npm install scripts are blocked.
"use strict";

const { spawn } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const { version } = require("./package.json");
const checksums = require("./checksums.json");

const windows = process.platform === "win32";
const names = { win32: "windows", darwin: "macos", linux: "linux" };
// Windows on Arm runs the x64 program.
const asset = windows ? "tubectx-windows-x64.exe" : `tubectx-${names[process.platform]}-${process.arch}`;

function cacheFolder() {
  const base = windows
    ? process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local")
    : process.env.XDG_CACHE_HOME || path.join(os.homedir(), ".cache");
  return path.join(base, "tubectx", version);
}

async function program() {
  const expected = checksums[asset];
  if (!expected) {
    throw new Error(`there is no ready-made program for ${process.platform} ${process.arch}. ` +
      "Install with Python instead: pipx install git+https://github.com/lohanidamodar/tubectx");
  }
  const file = path.join(cacheFolder(), asset);
  if (fs.existsSync(file)) return file;

  const base = process.env.TUBECTX_DOWNLOAD_URL || "https://github.com/lohanidamodar/tubectx/releases/download";
  const url = `${base}/v${version}/${asset}`;
  console.error(`Downloading tubectx ${version} (first run only)`);
  const response = await fetch(url);
  if (!response.ok) throw new Error(`could not download ${url}: ${response.status}`);
  const data = Buffer.from(await response.arrayBuffer());
  const actual = createHash("sha256").update(data).digest("hex");
  if (actual !== expected) throw new Error(`the download has the wrong checksum, so it was not used: ${url}`);

  fs.mkdirSync(path.dirname(file), { recursive: true });
  const temp = `${file}.${process.pid}.tmp`;
  fs.writeFileSync(temp, data, { mode: 0o755 });
  try {
    fs.renameSync(temp, file);
  } catch (error) {
    fs.rmSync(temp, { force: true });
    if (!fs.existsSync(file)) throw error; // otherwise another run got there first
  }
  return file;
}

program().then((file) => {
  const child = spawn(file, process.argv.slice(2), { stdio: "inherit" });
  for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => child.kill(signal));
  child.on("error", (error) => { console.error(`tubectx: ${error.message}`); process.exit(1); });
  child.on("exit", (code) => process.exit(code ?? 1));
}).catch((error) => {
  console.error(`tubectx: ${error.message}`);
  process.exit(1);
});
