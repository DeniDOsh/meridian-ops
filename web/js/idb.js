/* Meridian Ops — IndexedDB Snapshot Cache (Zero Tracking, Browser-Local Only) */
(function () {
  "use strict";

  const DB_NAME = "meridian_ops_db";
  const STORE = "snapshots";
  const KEY = "active_sqlite_v1";

  function openDb() {
    return new Promise((resolve, reject) => {
      if (typeof indexedDB === "undefined") {
        resolve(null);
        return;
      }
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE)) {
          db.createObjectStore(STORE);
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  async function loadSnapshot() {
    try {
      const db = await openDb();
      if (!db) return null;
      return await new Promise((resolve) => {
        const tx = db.transaction(STORE, "readonly");
        const req = tx.objectStore(STORE).get(KEY);
        req.onsuccess = () => resolve(req.result instanceof Uint8Array ? req.result : null);
        req.onerror = () => resolve(null);
      });
    } catch (_err) {
      return null;
    }
  }

  async function saveSnapshot(bytes) {
    try {
      const db = await openDb();
      if (!db || !(bytes instanceof Uint8Array)) return false;
      return await new Promise((resolve) => {
        const tx = db.transaction(STORE, "readwrite");
        tx.objectStore(STORE).put(bytes, KEY);
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => resolve(false);
      });
    } catch (_err) {
      return false;
    }
  }

  async function clearSnapshot() {
    try {
      const db = await openDb();
      if (!db) return false;
      return await new Promise((resolve) => {
        const tx = db.transaction(STORE, "readwrite");
        tx.objectStore(STORE).delete(KEY);
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => resolve(false);
      });
    } catch (_err) {
      return false;
    }
  }

  window.MeridianIDB = { loadSnapshot, saveSnapshot, clearSnapshot };
})();
