/* Meridian Ops — Classic Web Worker running Pyodide v0.26.4 + SQLite WASM */
"use strict";

const PYODIDE_BASE = "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/";
const APP_BASE = new URL("../", self.location.href).href;

let pyodide = null;
let ready = false;

async function fetchText(relPath) {
  const res = await fetch(APP_BASE + relPath, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status} loading ${relPath}`);
  return res.text();
}

async function fetchBytes(relPath) {
  const res = await fetch(APP_BASE + relPath, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status} loading ${relPath}`);
  return new Uint8Array(await res.arrayBuffer());
}

function callPythonDispatch(action, payload) {
  pyodide.globals.set("_rpc_action", action);
  pyodide.globals.set("_rpc_payload_json", JSON.stringify(payload || {}));
  const raw = pyodide.runPython(`
import json
from meridian import api as _meridian_api
_res = _meridian_api.dispatch(_rpc_action, json.loads(_rpc_payload_json))
json.dumps(_res)
`);
  return JSON.parse(raw);
}

async function initEngine() {
  self.postMessage({ type: "status", stage: "Loading Pyodide v0.26.4 runtime…" });
  importScripts(PYODIDE_BASE + "pyodide.js");

  pyodide = await loadPyodide({ indexURL: PYODIDE_BASE });

  self.postMessage({ type: "status", stage: "Loading SQLite3 package…" });
  await pyodide.loadPackage("sqlite3");

  self.postMessage({ type: "status", stage: "Mounting Python core & prebuilt DB…" });
  pyodide.FS.mkdirTree("/app/py/meridian");
  pyodide.FS.mkdirTree("/app/sql");

  const manifest = JSON.parse(await fetchText("py/manifest.json"));

  const [pyTexts, sqlTexts, dbBytes] = await Promise.all([
    Promise.all(manifest.py_files.map((name) => fetchText("py/meridian/" + name).then((text) => ({ name, text })))),
    Promise.all(manifest.sql_files.map((name) => fetchText("sql/" + name).then((text) => ({ name, text })))),
    fetchBytes("data/meridian_ops.sqlite"),
  ]);

  for (const item of pyTexts) {
    pyodide.FS.writeFile("/app/py/meridian/" + item.name, item.text);
  }
  for (const item of sqlTexts) {
    pyodide.FS.writeFile("/app/sql/" + item.name, item.text);
  }
  pyodide.FS.writeFile("/tmp/meridian_ops.sqlite", dbBytes);

  pyodide.runPython(`
import sys
if "/app/py" not in sys.path:
    sys.path.insert(0, "/app/py")
from meridian import api as _meridian_api
_meridian_api.configure("/tmp/meridian_ops.sqlite", "/app/sql")
`);

  // Shift prebuilt dates forward to visitor's today (~20 ms)
  const localToday = new Date();
  const yyyy = localToday.getFullYear();
  const mm = String(localToday.getMonth() + 1).padStart(2, "0");
  const dd = String(localToday.getDate()).padStart(2, "0");
  const targetDate = `${yyyy}-${mm}-${dd}`;

  const boot = callPythonDispatch("bootstrap", {
    shift_to_today: true,
    target_date: targetDate,
  });

  ready = true;
  self.postMessage({ type: "ready", result: boot });
}

self.onmessage = async (event) => {
  const msg = event.data || {};
  if (msg.type === "init") {
    try {
      await initEngine();
    } catch (err) {
      self.postMessage({
        type: "init_error",
        message: err && err.message ? err.message : String(err),
      });
    }
    return;
  }

  if (msg.type === "rpc") {
    if (!ready) {
      self.postMessage({
        type: "rpc_result",
        id: msg.id,
        result: {
          ok: false,
          data: null,
          error: { code: "NOT_READY", message: "Python SQLite engine is still booting." },
          meta: {},
        },
      });
      return;
    }
    try {
      const result = callPythonDispatch(msg.action, msg.payload || {});
      self.postMessage({ type: "rpc_result", id: msg.id, result });
    } catch (err) {
      self.postMessage({
        type: "rpc_result",
        id: msg.id,
        result: {
          ok: false,
          data: null,
          error: { code: "WORKER_ERROR", message: err && err.message ? err.message : String(err) },
          meta: {},
        },
      });
    }
  }
};
