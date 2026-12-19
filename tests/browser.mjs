import assert from "node:assert/strict";
import {spawn, spawnSync} from "node:child_process";
import {once} from "node:events";
import {mkdtemp, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {createInterface} from "node:readline";
import {setTimeout as delay} from "node:timers/promises";

export const browser = process.env.CHROME_BIN || ["chromium", "chromium-browser", "google-chrome"]
  .find((command) => spawnSync(command, ["--version"], {stdio: "ignore"}).status === 0);

export async function waitFor(read, ready, attempts = 100) {
  for (let attempt = 0; attempt < attempts; attempt++) {
    const value = await read();
    if (ready(value)) return value;
    await delay(50);
  }
  assert.fail("Timed out waiting for the chart or browser");
}

function devtools(socket) {
  const pending = new Map();
  let id = 0;
  socket.addEventListener("message", ({data}) => {
    const {id, result, error} = JSON.parse(data);
    const request = pending.get(id);
    if (!request) return;
    pending.delete(id);
    if (error) request.reject(new Error(error.message));
    else request.resolve(result);
  });
  return (method, params) => new Promise((resolve, reject) => {
    pending.set(++id, {resolve, reject});
    socket.send(JSON.stringify({id, method, params}));
  });
}

export async function withBrowser(run, {localFixture = false} = {}) {
  const profile = await mkdtemp(join(tmpdir(), "canones-timeline-"));
  let chrome;
  let socket;
  try {
    chrome = spawn(browser, [
      "--headless", ...(localFixture ? ["--no-sandbox"] : []), "--disable-dev-shm-usage", "--disable-gpu", "--no-first-run",
      "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--window-size=1280,1000", "about:blank",
    ], {stdio: ["ignore", "ignore", "pipe"]});
    let port;
    createInterface({input: chrome.stderr}).on("line", line => {
      console.error(line);
      port ??= line.match(/^DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)\//)?.[1];
    });
    const page = await waitFor(async () => {
      assert.equal(chrome.exitCode, null, `${browser} exited before DevTools started`);
      if (!port) return;
      const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      return targets.find(target => target.type === "page" && target.webSocketDebuggerUrl);
    }, Boolean, 300);
    socket = new WebSocket(page.webSocketDebuggerUrl);
    await Promise.race([
      once(socket, "open"),
      once(socket, "error").then(() => assert.fail("Could not connect to Chromium")),
    ]);
    const call = devtools(socket);
    async function evaluate(expression) {
      const {result, exceptionDetails} = await call("Runtime.evaluate", {expression, returnByValue: true});
      assert(!exceptionDetails, exceptionDetails?.exception?.description);
      return result.value;
    }
    await run(call, evaluate);
  } finally {
    socket?.close();
    if (chrome && chrome.exitCode === null && chrome.signalCode === null) {
      const exited = once(chrome, "exit");
      chrome.kill();
      await exited;
    }
    await rm(profile, {recursive: true, force: true, maxRetries: 3});
  }
}
