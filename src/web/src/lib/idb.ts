import { openDB } from "idb";

const DB_NAME = "workbench-buffer";
const STORE = "drafts";

interface BufferRecord {
  key: string;
  text: string;
  at: number;
}

function dbPromise() {
  return openDB(DB_NAME, 1, {
    upgrade(db) {
      if (!db.objectStoreNames.contains(STORE)) {
        db.createObjectStore(STORE, { keyPath: "key" });
      }
    },
  });
}

export async function saveBuffer(key: string, text: string): Promise<void> {
  const db = await dbPromise();
  await db.put(STORE, { key, text, at: Date.now() } satisfies BufferRecord);
}

export async function loadBuffer(key: string): Promise<BufferRecord | null> {
  const db = await dbPromise();
  return ((await db.get(STORE, key)) as BufferRecord) ?? null;
}

export async function clearBuffer(key: string): Promise<void> {
  const db = await dbPromise();
  await db.delete(STORE, key);
}
