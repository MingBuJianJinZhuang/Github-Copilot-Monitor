async page => {
    const origin = "http://127.0.0.1:18489";
    await page.goto(origin + "/api/health");
    await page.evaluate(async () => {
        const stale = await caches.open("copilot-monitor-static-v10");
        await stale.put("/assets/css/style.css", new Response("obsolete"));
        const unrelated = await caches.open("unrelated-fixture");
        await unrelated.put("/assets/test.txt", new Response("preserve"));
    });
    await page.goto(origin + "/");
    await page.waitForFunction(() => navigator.serviceWorker.controller !== null);
    const result = await page.evaluate(async () => {
        const response = await fetch("/api/health");
        const headers = response.headers.get("cache-control");
        const privateResponse = await fetch("/api/usage");
        const keys = await caches.keys();
        const staticFiles = (await (await caches.open("copilot-monitor-static-v11")).keys())
            .map(request => new URL(request.url).pathname + new URL(request.url).search);
        const style = await (await fetch("/assets/css/style.css?v=11")).text();
        return { headers, privateStatus: privateResponse.status, keys, staticFiles, style };
    });
    if (result.keys.includes("copilot-monitor-static-v10") ||
        !result.keys.includes("unrelated-fixture") ||
        !result.keys.includes("copilot-monitor-static-v11")) throw new Error("Cache upgrade failed");
    if (result.staticFiles.length !== 6 ||
        result.staticFiles.some(file => file.startsWith("/api/") || file === "/") ||
        !result.staticFiles.includes("/assets/js/history-chart.js?v=11") ||
        !result.style.includes(".overview-grid") || result.style.includes("obsolete")) {
        throw new Error("Static asset allowlist or refresh failed");
    }
    if (result.headers !== "no-store" || result.privateStatus !== 401) {
        throw new Error("API caching or session behavior changed");
    }
    return "Real browser Service Worker: v10 removed; v11 served; unrelated cache retained; APIs bypassed";
}
