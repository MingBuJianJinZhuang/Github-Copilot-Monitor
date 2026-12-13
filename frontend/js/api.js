window.CopilotAPI = (() => {
    async function request(path, options = {}) {
        const response = await fetch(path, {
            ...options, credentials: "same-origin", cache: "no-store",
        });
        if (!response.ok) {
            const error = new Error("请求失败");
            error.status = response.status;
            throw error;
        }
        return response.status === 204 ? null : response.json();
    }

    async function post(path, data) {
        const { csrf_token } = await request("/api/auth/csrf");
        if (!csrf_token) throw new Error("无法初始化安全会话");
        return request(path, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf_token },
            body: JSON.stringify(data),
        });
    }

    return {
        me: () => request("/api/auth/me"),
        login: password => post("/api/auth/login", { password }),
        logout: () => post("/api/auth/logout", {}),
        usage: () => request("/api/usage"),
        refresh: () => post("/api/refresh", {}),
        backfill: () => post("/api/history/backfill", {}),
        refreshStatus: signal => request("/api/refresh/status", { signal }),
        history: (year, month, signal) => request("/api/history?year=" + year + "&month=" + month, { signal }),
    };
})();
