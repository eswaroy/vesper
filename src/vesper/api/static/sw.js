// The phone's service worker (W13, documents/phone-continuity.md). Registered only on the tailnet
// page, never on the laptop. It does four small things:
//
// 1. When the laptop cannot be reached, opening vesper shows the capture box instead of an error.
//    Only that page and its own files are stored here; never a request, an answer or the main page.
// 2. Something shared from another app is kept, sealed, before the laptop is ever asked.
// 3. What was kept is sent when the connection comes back, even with the page closed.
// 4. A push says "vesper needs you", and nothing else: it carries no words at all, by design.
importScripts("/static/queue.js");

const CACHE = "vesper-capture-2"; // the Capture board's page (2026-11-15)
const SHELL = ["/capture", "/static/capture.css", "/static/capture.js", "/static/queue.js", "/static/icon.svg",
               "/static/icon-192.png", "/static/icon-512.png", "/manifest.webmanifest"];
const WAIT_MS = 4000;

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((names) => Promise.all(names.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
    .then(() => self.clients.claim()));
});

function withinTime(request) {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), WAIT_MS);
  return fetch(request, { signal: stop.signal }).finally(() => clearTimeout(timer));
}

async function opening(request) {
  try {
    return await withinTime(request);
  } catch (_) {
    return (await caches.match("/capture")) || Response.error();
  }
}

async function shellFile(request) {
  try {
    return await withinTime(request); // always the laptop's own copy while it can be reached
  } catch (_) {
    return (await caches.match(request)) || Response.error();
  }
}

// Android's share sheet: text, a link, or a file. Someone else's words, kept apart from the owner's.
async function shared(request) {
  try {
    const form = await request.formData();
    const file = form.get("file");
    const text = String(form.get("text") || "").trim();
    const link = String(form.get("url") || "").trim();
    const title = String(form.get("title") || "").trim();
    if (file && file.size) {
      await VQ.keep("file", await file.arrayBuffer(), file.name, { name: file.name, words: "" });
    } else if (text || link) {
      const words = [title, text, link].filter(Boolean).join("\n");
      await VQ.keep(link && !text ? "link" : "text", { words: "", shared: words }, words.slice(0, 80));
    }
    VQ.flush().catch(() => {});
    return Response.redirect("/capture?shared=1", 303);
  } catch (_) {
    return Response.redirect("/capture?shared=0", 303);
  }
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== location.origin) return;
  if (event.request.method === "POST" && url.pathname === "/share") {
    event.respondWith(shared(event.request));
  } else if (event.request.method === "GET" && event.request.mode === "navigate") {
    event.respondWith(opening(event.request));
  } else if (event.request.method === "GET" && SHELL.includes(url.pathname)) {
    event.respondWith(shellFile(event.request));
  }
});

self.addEventListener("sync", (event) => {
  if (event.tag === "vesper-send") {
    event.waitUntil(VQ.flush().then((said) => {
      if (said.held) throw new Error("the laptop is not answering yet"); // the browser tries again
    }));
  }
});

self.addEventListener("push", (event) => {
  // Google carries that this phone should wake, and when. The words are read from vesper itself.
  event.waitUntil(self.registration.showNotification("vesper", {
    body: "vesper needs you. Open it to see.",
    icon: "/static/icon-192.png",
    tag: "vesper",
    renotify: true,
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(self.clients.matchAll({ type: "window" }).then((open) => {
    const page = open.find((client) => new URL(client.url).pathname === "/");
    return page ? page.focus() : self.clients.openWindow("/");
  }));
});
