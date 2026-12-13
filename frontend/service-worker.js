"use strict";

const CACHE_PREFIX = "copilot-monitor-static-";
const CACHE_NAME = CACHE_PREFIX + "v11";
const STATIC_ASSETS = [
    "/assets/css/style.css?v=11",
    "/assets/js/api.js?v=11",
    "/assets/js/history-chart.js?v=11",
    "/assets/js/app.js?v=11",
    "/assets/assets/icon.svg",
    "/manifest.webmanifest",
];

self.addEventListener("install", event => {
    event.waitUntil((async () => {
        const cache = await caches.open(CACHE_NAME);
        await cache.addAll(STATIC_ASSETS);
        await self.skipWaiting();
    })());
});

self.addEventListener("activate", event => {
    event.waitUntil((async () => {
        const keys = await caches.keys();
        await Promise.all(keys.filter(key => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME)
            .map(key => caches.delete(key)));
        await self.clients.claim();
    })());
});

self.addEventListener("fetch", event => {
    const request = event.request;
    const url = new URL(request.url);
    if (url.origin !== self.location.origin || request.method !== "GET" ||
        !STATIC_ASSETS.includes(url.pathname + url.search)) return;

    event.respondWith((async () => {
        const cache = await caches.open(CACHE_NAME);
        const cached = await cache.match(request);
        if (cached) return cached;
        const response = await fetch(request);
        if (response.ok && response.type === "basic") await cache.put(request, response.clone());
        return response;
    })());
});
