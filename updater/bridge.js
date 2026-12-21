"use strict";
// Loaded by the instrument's existing Node 8 server at manual bootstrap.
const fs = require("fs");
const path = require("path");
const os = require("os");
const execFile = require("child_process").execFile;
const config = require("./config.json");
const limit = 12 * 1024 * 1024;

function localOrigin(req) {
  const host = req.headers.host;
  if (!host || req.headers.origin !== "http://" + host) return false;
  const names = ["localhost", "bela.local", os.hostname().toLowerCase() + ".local"];
  const interfaces = os.networkInterfaces();
  Object.keys(interfaces).forEach(k => interfaces[k].forEach(i => names.push(i.address)));
  return names.some(n => host === n + ":3001");
}

module.exports = function bridge(directory) {
  const slot = path.basename(fs.realpathSync(directory));
  const version = require(path.join(directory, "manifest.json")).version;
  const device = {version, model: config.model, timing: config.backend.indexOf("template-api.js") !== -1};
  let running = false;
  return function handle(req, res, route) {
    const send = (code, data) => {
      res.writeHead(code, {"Content-Type":"application/json","Cache-Control":"no-store","X-Content-Type-Options":"nosniff"});
      res.end(JSON.stringify(data));
    };
    const action = route.slice("/api/app-updates/".length);
    if (req.method === "GET" && action === "device.js") {
      res.writeHead(200, {"Content-Type":"application/javascript", "Cache-Control":"no-store"});
      return res.end("document.documentElement.classList.add('agbau-managed');window.__AGBAU_DEVICE__=" + JSON.stringify(device) + ";");
    }
    if (req.method === "GET" && action === "health") return send(200, {slot, version});
    const args = [path.join(__dirname, "updater.py"), action];
    const upload = action === "upload";
    if (req.method !== "GET" || action !== "status") {
      if (req.method !== "POST" || !["check","upload","install","restore"].includes(action))
        return send(405, {error:"Unknown update request."});
      if (!localOrigin(req) || req.headers["x-agbau-update"] !== "1")
        return send(403, {error:"Open Setup on this instrument’s local address."});
      if (running) return send(409, {error:"Another update is in progress."});
      if (upload && !(+req.headers["content-length"] > 0 && +req.headers["content-length"] <= limit))
        return send(413, {error:"Select a ZIP up to 12 MiB."});
      if (action === "install" || action === "restore") {
        const expected = req.headers["x-agbau-expected"] || "";
        if (!/^(?:[a-f0-9]{64}|[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6})$/.test(expected))
          return send(400, {error:"Check the release again."});
        args.push("--expected", expected);
      }
      running = true;
    }
    const child = execFile("/usr/bin/python3", args, {timeout:60000, maxBuffer:65536}, (err, stdout) => {
      if (action !== "status") running = false;
      let data;
      try { data = JSON.parse(stdout); }
      catch (_) { data = {error:"Update service unavailable. Check the instrument and retry."}; }
      send(err || data.error ? 400 : 200, data);
    });
    child.stdin.on("error", () => {});
    if (upload) {
      req.on("aborted", () => child.kill());
      req.pipe(child.stdin);
    } else child.stdin.end();
  };
};
