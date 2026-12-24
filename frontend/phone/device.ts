// Only non-extractable CryptoKeys and an opaque device id persist. No readings,
// pairing addresses, verification codes or desktop session cookies are stored.
export type DeviceKeys = {
  id: string;
  outbound: CryptoKey;
  inbound: CryptoKey;
};
export class StorageFailure extends Error {}
function open() {
  return new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open("shizhi-reading", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("device");
    request.onsuccess = () => resolve(request.result);
    request.onblocked = request.onerror = () => reject(new StorageFailure());
  });
}

export async function stored(
  save?: DeviceKeys | string,
): Promise<DeviceKeys | undefined> {
  let db: IDBDatabase | undefined;
  try {
    db = await open();
    const t = db.transaction("device", save ? "readwrite" : "readonly");
    const store = t.objectStore("device");
    const read = store.get("active");
    return await new Promise<DeviceKeys | undefined>((resolve, reject) => {
      read.onsuccess = () => {
        if (typeof save === "string") {
          // A stale page cannot clear a newer pairing in a different tab.
          if (read.result?.id === save) store.delete("active");
        } else if (save) store.put(save, "active");
      };
      t.oncomplete = () => resolve(read.result);
      t.onabort = t.onerror = () => reject(new StorageFailure());
    });
  } catch {
    throw new StorageFailure();
  } finally {
    db?.close();
  }
}
