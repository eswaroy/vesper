// What the phone keeps until the laptop can take it (W13, documents/phone-continuity.md). Loaded by
// the capture page, the main page and the service worker, so one queue has one set of rules.
//
// In the browser's own database, on the phone only, sealed with a key the browser made and will not
// hand out (AES-GCM, non-extractable). That protects a copied browser profile, not an unlocked phone
// in someone's hand: revoking the phone at the laptop is the answer to that.
//
// A capture leaves only when the laptop answers that it has it, and sending the same one twice is
// one capture there. Voice notes are the owner's written exception to "audio is never stored": kept
// here until the laptop has heard them, then deleted. Nothing is sent to anyone but the laptop.
const VQ = (() => {
  const NAME = "vesper-phone";
  const MAX_ITEMS = 200;
  const MAX_BYTES = 60 * 1000 * 1000;
  const EXPIRES_MS = 14 * 24 * 3600 * 1000; // said to be expired, and kept for the owner to see
  let opened = null;

  function database() {
    if (opened) return opened;
    opened = new Promise((resolve, reject) => {
      const request = indexedDB.open(NAME, 1);
      request.onupgradeneeded = () => {
        request.result.createObjectStore("items", { keyPath: "client_id" });
        request.result.createObjectStore("held");
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    return opened;
  }

  async function run(store, mode, work) {
    const db = await database();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction(store, mode);
      const request = work(transaction.objectStore(store));
      transaction.oncomplete = () => resolve(request ? request.result : undefined);
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error);
    });
  }

  const read = (name) => run("held", "readonly", (s) => s.get(name));
  const write = (name, value) => run("held", "readwrite", (s) => s.put(value, name));

  async function sealKey() {
    let key = await read("seal");
    if (!key) {
      key = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
      await write("seal", key);
    }
    return key;
  }

  async function seal(bytes) {
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const sealed = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, await sealKey(), bytes);
    return { iv, sealed };
  }

  const open = async (item) =>
    crypto.subtle.decrypt({ name: "AES-GCM", iv: item.iv }, await sealKey(), item.sealed);

  const list = () => run("items", "readonly", (s) => s.getAll());
  const remove = (id) => run("items", "readwrite", (s) => s.delete(id));
  const update = (item) => run("items", "readwrite", (s) => s.put(item));
  const newId = () => `c-${Date.now().toString(36)}-${crypto.randomUUID()}`;

  const encoded = (value) => new TextEncoder().encode(JSON.stringify(value)).buffer;
  const decoded = (buffer) => JSON.parse(new TextDecoder().decode(buffer));

  // What the capture page shows and a file's name are the owner's words too: sealed like the rest.
  // Only the kind, the time and the size are in the clear, as the queue needs them unopened.
  async function details(item) {
    return decoded(await crypto.subtle.decrypt({ name: "AES-GCM", iv: item.about.iv }, await sealKey(), item.about.sealed));
  }

  // kind, the words as a JSON body, or a file's or a voice note's bytes
  async function keep(kind, payload, shown, extra) {
    const held = await list();
    const bytes = payload instanceof ArrayBuffer ? payload : encoded(payload);
    const total = held.reduce((sum, item) => sum + item.size, 0);
    if (held.length >= MAX_ITEMS || total + bytes.byteLength > MAX_BYTES) {
      throw new Error("This phone is holding as much as it can until the laptop is back.");
    }
    const { iv, sealed } = await seal(bytes);
    const item = { client_id: newId(), kind, at: Date.now(), iv, sealed, size: bytes.byteLength,
                   raw: payload instanceof ArrayBuffer, status: "waiting",
                   about: await seal(encoded({ shown: shown || kind, ...(extra || {}) })) };
    await update(item);
    if (self.registration && self.registration.sync) {
      self.registration.sync.register("vesper-send").catch(() => {});
    } else if (self.navigator && navigator.serviceWorker) {
      navigator.serviceWorker.ready
        .then((worker) => worker.sync && worker.sync.register("vesper-send"))
        .catch(() => {});
    }
    return item;
  }

  const setToken = (token) => write("token", token);
  const getToken = () => read("token");

  async function sendOne(item, token) {
    const plain = await open(item);
    const headers = { "X-Vesper-Token": token };
    const at = Math.round(item.at / 1000);
    if (item.raw) {
      const path = item.kind === "voice" ? "/api/inbox/voice" : "/api/inbox/file";
      const query = new URLSearchParams({ client_id: item.client_id, captured_at: String(at) });
      const about = await details(item);
      if (about.name) query.set("name", about.name);
      if (about.words) query.set("words", about.words);
      return fetch(`${path}?${query}`, { method: "POST", headers, body: plain });
    }
    const body = { ...JSON.parse(new TextDecoder().decode(plain)), client_id: item.client_id,
                   kind: item.kind, captured_at: at };
    return fetch("/api/inbox/add", { method: "POST", headers: { ...headers, "Content-Type": "application/json" },
                                     body: JSON.stringify(body) });
  }

  // Oldest first, until the laptop stops answering. Returns what happened, for the page to say.
  let sending = null;
  function flush() {
    if (!sending) sending = flushing().finally(() => { sending = null; });
    return sending;
  }

  async function flushing() {
    const token = await getToken();
    const said = { sent: 0, held: 0, reachable: null, why: "" };
    if (!token) return { ...said, why: "unpaired" };
    const items = (await list()).sort((a, b) => a.at - b.at);
    for (const item of items) {
      if (Date.now() - item.at > EXPIRES_MS) {
        if (item.status !== "expired") await update({ ...item, status: "expired" });
        continue;
      }
      if (item.status === "failed" && item.tried_for === token) continue; // said why; yours to clear
      let reply;
      try {
        reply = await sendOne(item, token);
      } catch (_) {
        said.reachable = false;
        said.held += 1;
        break;
      }
      said.reachable = true;
      if (reply.ok) {
        await remove(item.client_id);
        said.sent += 1;
      } else if (reply.status === 422) { // heard, and nothing was in it
        await remove(item.client_id);
      } else if (reply.status === 401) {
        said.why = "unpaired";
        break;
      } else if (reply.status >= 500 || reply.status === 423) { // not now; it stays
        said.held += 1;
        if (reply.status === 507) said.why = "full";
        break;
      } else {
        const data = await reply.json().catch(() => ({}));
        await update({ ...item, status: "failed", why: data.error || `refused (${reply.status})`, tried_for: token });
      }
    }
    return said;
  }

  return { keep, list, details, remove, flush, setToken, getToken, EXPIRES_MS, MAX_BYTES };
})();
