"use strict";

const CACHE_NAME = "copilot-monitor-static-v3";
const STATIC_ASSETS = [
  "/assets/css/style.css",
  "/assets/js/api.js",
  "/assets/js/app.js",
  "/assets/assets/icon.svg",
  "/manifest.webmanifest"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);

  // Never intercept API calls, non-GET requests, or cross-origin requests.
  // Authenticated JSON and session-related responses are never cached.
  if (url.origin !== self.location.origin ||
      url.pathname.startsWith("/api/") ||
      request.method !== "GET") {
    return;
  }

  if (!STATIC_ASSETS.includes(url.pathname)) return;

  event.respondWith((async () => {
    const cached = await caches.match(request);
    if (cached) return cached;
    const response = await fetch(request);
    if (response.ok && response.type === "basic") {
      const cache = await caches.open(CACHE_NAME);
      await cache.put(request, response.clone());
    }
    return response;
  })());
});
