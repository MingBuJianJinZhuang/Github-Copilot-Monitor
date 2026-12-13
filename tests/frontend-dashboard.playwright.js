async page => {
    const base = "http://127.0.0.1:18489";
    const password = "temp-test-password";
    const account = "fixture-account";
    const requests = { login: 0, logout: 0, usage: 0, refresh: 0, backfill: 0, history: [] };
    const csrfChecks = [];
    const require = (condition, message) => {
        if (!condition) throw new Error(message);
    };
    const gate = () => {
        let release;
        const pending = new Promise(resolve => { release = resolve; });
        return { pending, release };
    };
    const wait = async (condition, message) => {
        const deadline = Date.now() + 5000;
        while (Date.now() < deadline) {
            if (await condition()) return;
            await new Promise(resolve => setTimeout(resolve, 30));
        }
        throw new Error(message);
    };
    const fixtureQuota = {
        included_credits: 200, used_credits: 80, remaining_credits: 120,
        used_percentage: 40, plan: "Copilot Pro", account_status: "有效",
        reset_date: "2027-01-01", remaining_time: "20 天",
    };
    const makeUsage = (quota, billed_credits, models = []) => ({
        quota, billed_credits, models, updated_at: "2026-12-12T10:00:00+08:00",
    });
    const normalUsage = makeUsage(fixtureQuota, 50, [
        { name: "零用量模型", billed_credits: 0, percentage: 0 },
        { name: "常用模型", billed_credits: 17, percentage: 34 },
        { name: "<b>图表模型</b>", billed_credits: 33, percentage: 66 },
    ]);
    const monthRelative = delta => {
        const now = new Date();
        now.setDate(1);
        now.setMonth(now.getMonth() + delta);
        return [now.getFullYear(), now.getMonth() + 1];
    };
    const keyFor = (year, month) => year + "-" + String(month).padStart(2, "0");
    const [year, month] = monthRelative(0);
    const currentMonth = keyFor(year, month);
    const lastMonth = keyFor(...monthRelative(-1));
    const earlierMonth = keyFor(...monthRelative(-2));
    const dateFor = (key, day) => key + "-" + String(day).padStart(2, "0");
    const snapshot = (key, day, billed_credits, name) => ({
        record_date: dateFor(key, day), billed_credits,
        models: [{ name, billed_credits }],
    });
    const days = [
        snapshot(currentMonth, 1, 10, "首日模型"),
        snapshot(currentMonth, 2, 20, "次日模型"),
        snapshot(currentMonth, 4, 35, "第四日模型"),
    ];
    const boot = gate();
    let loggedIn = false;
    let connectionError = false;
    let logoutError = false;
    let backfillError = true, backfilled = false;
    let delayedBackfill;
    let refreshState = { auto_enabled: true, result: "never", next_refresh_at: "2026-12-12T09:00:00Z" };
    let historyError = false;
    let delayedLastMonth;
    let delayedRefresh;
    const json = (route, data, status = 200, headers = {}) =>
        route.fulfill({ json: data, status, headers: { "cache-control": "no-store", ...headers } });

    await page.route(url => url.origin === base && url.pathname.startsWith("/api/"), async route => {
        const request = route.request();
        const url = new URL(request.url());
        const headers = await request.allHeaders();
        const hasCookie = /(?:^|; )copilot_monitor_session=mock-session(?:;|$)/.test(headers.cookie || "");
        const authenticated = loggedIn && hasCookie;
        if (url.pathname === "/api/auth/csrf") {
            return json(route, { csrf_token: authenticated ? "session-csrf" : "anonymous-csrf" });
        }
        if (url.pathname === "/api/auth/me") {
            await boot.pending;
            return json(route, { authenticated, username: account });
        }
        if (url.pathname === "/api/auth/login"
            || (authenticated && ["/api/auth/logout", "/api/refresh", "/api/history/backfill"].includes(url.pathname))) {
            csrfChecks.push(request.method() === "POST"
                && headers["x-csrf-token"] === (authenticated ? "session-csrf" : "anonymous-csrf"));
        }
        if (url.pathname === "/api/auth/login") {
            requests.login++;
            if (connectionError) return route.abort("internetdisconnected");
            if (request.postDataJSON().password !== password) {
                return json(route, { detail: "Invalid password" }, 401);
            }
            loggedIn = true;
            return json(route, { authenticated: true, username: account }, 200, {
                "set-cookie": "copilot_monitor_session=mock-session; Path=/; HttpOnly; SameSite=Lax",
            });
        }
        if (!authenticated) return json(route, { detail: "Authentication required" }, 401);
        if (url.pathname === "/api/auth/logout") {
            requests.logout++;
            if (logoutError) return json(route, { detail: "Temporary logout failure" }, 502);
            loggedIn = false;
            return json(route, { authenticated: false }, 200, {
                "set-cookie": "copilot_monitor_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax",
            });
        }
        if (url.pathname === "/api/usage") {
            requests.usage++;
            return json(route, normalUsage);
        }
        if (url.pathname === "/api/refresh/status") return json(route, refreshState);
        if (url.pathname === "/api/refresh") {
            requests.refresh++;
            if (delayedRefresh) await delayedRefresh.pending;
            refreshState = { ...refreshState, result: "success", last_attempt_at: "2026-12-12T08:01:00Z",
                last_success_at: "2026-12-12T08:02:00Z" };
            return json(route, makeUsage(null, 63));
        }
        if (url.pathname === "/api/history/backfill") {
            requests.backfill++;
            if (backfillError) return json(route, { detail: "GitHub history is incomplete" }, 502);
            await delayedBackfill.pending;
            backfilled = true;
            return json(route, { days_checked: 4, days_saved: 1 });
        }
        if (url.pathname === "/api/history") {
            const year = Number(url.searchParams.get("year"));
            const month = Number(url.searchParams.get("month"));
            const key = keyFor(year, month);
            requests.history.push(key);
            if (historyError && key === currentMonth) {
                return json(route, { detail: "Usage history is unavailable" }, 502);
            }
            const result = key === currentMonth
                ? (backfilled ? [...days, snapshot(key, 2, 13, "回填模型")] : days)
                : key === lastMonth ? [snapshot(key, 4, 5, "上个月的单点模型")] : [];
            if (key === lastMonth && delayedLastMonth) {
                const delay = delayedLastMonth;
                delayedLastMonth = null;
                try {
                    await delay.pending;
                    return await json(route, { year, month, days: result });
                } catch {
                    return;
                } finally {
                    delay.finished.release();
                }
            }
            return json(route, { year, month, days: result });
        }
        return json(route, { detail: "Unexpected mock API route" }, 404);
    });

    const $ = selector => page.locator(selector);
    const tab = name => page.getByRole("tab", { name, exact: true });
    const login = page.locator("#login-form");
    const dashboard = $("#app-view");
    const refresh = page.getByRole("button", { name: /刷新/ }).first();
    const logout = page.getByRole("button", { name: /退出/ }).first();
    const backfill = $("#backfill");
    const points = $("#history-chart [data-record-date]");
    const rows = $("#history-list button[data-record-date]");
    const shows = async (locator, pattern, message) =>
        wait(async () => pattern.test(await locator.textContent({ timeout: 2000 }) || ""), message);
    const visible = locator => locator.waitFor({ state: "visible", timeout: 5000 });
    const submit = async value => {
        await $("#password").fill(value);
        await login.getByRole("button", { name: /登录/ }).click();
    };
    const readMonth = () => $("#history-month").textContent();

    await page.goto(base + "/", { waitUntil: "domcontentloaded" });
    await visible($("#boot-view"));
    boot.release();
    await visible(login);
    await submit("incorrect-password");
    await shows($("#login-error"), /密码|password/i, "Login did not distinguish a wrong password");
    connectionError = true;
    await submit(password);
    await shows($("#login-error"), /网络|连接|network/i, "Login did not distinguish a network failure");
    connectionError = false;
    await submit(password);
    await visible(dashboard);
    await shows($("#remaining"), /120/, "Quota did not populate on login");
    await shows($("#billed-total"), /50/, "Initial billed total is missing");
    await shows($("#refresh-result"), /尚未刷新/, "Initial refresh result is missing");
    const formatRefreshTime = value => page.evaluate(timestamp => new Intl.DateTimeFormat("zh-CN",
        { dateStyle: "medium", timeStyle: "short" }).format(new Date(timestamp)), value);
    require(await $("#next-refresh-at").textContent() === await formatRefreshTime(refreshState.next_refresh_at),
        "Upcoming refresh time is missing");
    require(requests.usage === 1 && requests.history.length === 0, "Login must load usage once and defer history");
    require(await tab("概览").getAttribute("aria-selected") === "true", "Overview is not selected on login");

    for (const width of [320, 390, 768, 1280]) {
        await page.setViewportSize({ width, height: 800 });
        await page.evaluate(() => window.scrollTo(0, 0));
        await visible(tab("概览"));
        const bounds = await tab("概览").boundingBox();
        require(bounds && bounds.x >= 0 && bounds.x + bounds.width <= width + 1,
            "Navigation clipped at width " + width);
        require(width < 768 ? bounds.y > 680 && bounds.y + bounds.height <= 801 : bounds.y < 220,
            "Navigation not at the expected edge at width " + width);
        const layoutFits = await page.evaluate(() =>
            Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) <= innerWidth + 1);
        require(layoutFits, "Horizontal overflow at width " + width);
    }
    await page.setViewportSize({ width: 390, height: 800 });
    await tab("模型").click();
    const modelList = $("#models");
    await visible(modelList.getByText("<b>图表模型</b>", { exact: true }));
    await visible(modelList.getByText("零用量模型", { exact: true }));
    const modelSequence = await modelList.textContent();
    require(modelSequence.indexOf("<b>图表模型</b>") < modelSequence.indexOf("常用模型")
        && modelSequence.indexOf("常用模型") < modelSequence.indexOf("零用量模型"),
        "Models not in descending billing order");
    require(requests.history.length === 0, "Model tab unexpectedly read history");

    await tab("历史").click();
    await wait(async () => await points.count() === 3, "Current month trend did not render three snapshots");
    require(requests.history[0] === currentMonth, "History did not default to current month");
    const path = await $("#history-chart path.trend-series").getAttribute("d");
    require((path.match(/M/g) || []).length === 2 && (path.match(/L/g) || []).length === 1,
        "Trend connected across a missing day");
    const firstDate = dateFor(currentMonth, 1);
    const fourthDate = dateFor(currentMonth, 4);
    await $("#history-chart [data-record-date='" + firstDate + "']").click();
    require(await $("#history-list button[data-record-date='" + firstDate + "']").getAttribute("aria-pressed") === "true",
        "Chart selection did not update the date list");
    await shows($("#history-detail"), /首日模型/, "Chart selection did not update snapshot details");
    await $("#history-list button[data-record-date='" + fourthDate + "']").press("Enter");
    require(await $("#history-chart [data-record-date='" + fourthDate + "']").evaluate(el => el.classList.contains("is-selected")),
        "Keyboard date selection did not update the chart");
    await shows($("#history-detail"), /第四日模型/, "Keyboard selection did not update snapshot details");

    delayedLastMonth = { ...gate(), finished: gate() };
    const heldMonth = delayedLastMonth;
    await $("#prev-month").click();
    await wait(() => requests.history.includes(lastMonth), "First month switch did not dispatch");
    await $("#prev-month").click();
    await wait(() => requests.history.includes(earlierMonth), "Second month switch did not dispatch while first was pending");
    await wait(async () => await points.count() === 0 && await rows.count() === 0, "Empty month retained old snapshots");
    const selectedMonth = await readMonth();
    heldMonth.release();
    await heldMonth.finished.pending;
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    require(await readMonth() === selectedMonth && await rows.count() === 0,
        "Slower stale response replaced the selected month");
    require(requests.usage === 1, "History month switching re-requested usage");

    await $("#next-month").click();
    await wait(async () => await points.count() === 1 && await rows.count() === 1, "Single snapshot month did not render");
    require(!(await backfill.isVisible()), "Backfill action appeared for a past month");
    const singlePath = await $("#history-chart path.trend-series").getAttribute("d");
    require((singlePath.match(/M/g) || []).length === 1 && !singlePath.includes("L"),
        "Single snapshot rendered a spurious trend line");
    await $("#next-month").click();
    await wait(async () => await points.count() === 3, "Could not return to present month");

    await visible(backfill);
    const historyBeforeBackfill = requests.history.length;
    await backfill.click();
    await shows($("#backfill-status"), /未取齐.*未写入/, "Backfill failure did not explain that no history was saved");
    require(requests.history.length === historyBeforeBackfill && await rows.count() === 3,
        "Failed backfill changed history");
    backfillError = false;
    delayedBackfill = gate();
    await backfill.click();
    await wait(() => requests.backfill === 2, "Backfill did not dispatch");
    require(await backfill.isDisabled(), "Backfill could be repeated while running");
    await backfill.evaluate(button => { button.click(); button.click(); });
    delayedBackfill.release();
    await shows($("#backfill-status"), /已补齐或修复 1 天/, "Backfill success count was missing");
    await wait(async () => await rows.count() === 4, "Backfilled history did not render");
    require(requests.backfill === 2 && requests.history.length === historyBeforeBackfill + 1
        && requests.usage === 1 && requests.refresh === 0, "Backfill sent duplicate or unrelated requests");

    historyError = true;
    delayedRefresh = gate();
    await refresh.click();
    await wait(() => requests.refresh === 1, "Manual refresh request did not dispatch");
    await refresh.evaluate(button => { button.click(); button.click(); });
    delayedRefresh.release();
    await shows($("#billed-total"), /63/, "History failure blocked fresh billing data");
    await shows($("#history-status"), /失败|无法|不可用|unavailable/i, "History failure has no distinct feedback");
    require(requests.refresh === 1, "Repeated refresh caused multiple POST requests");
    await tab("概览").click();
    await shows($("#remaining"), /—|不可用|暂无/, "Unavailable quota displayed a previous balance");
    await shows($("#refresh-result"), /刷新成功/, "Refresh result did not update after a successful POST");
    require(await $("#last-success-at").textContent() === await formatRefreshTime(refreshState.last_success_at),
        "Last success differs from server status");
    await tab("模型").click();
    require(!(await modelList.getByText("零用量模型", { exact: true }).isVisible()), "Empty-model state retained old model");

    logoutError = true;
    await logout.click();
    await wait(() => requests.logout === 1, "Logout did not request the server");
    await shows(dashboard, /退出失败|无法退出|暂时无法退出|未能退出|Temporary logout failure/, "Logout failure has no feedback");
    require(await dashboard.isVisible(), "Network/server failure pretended to sign out");
    logoutError = false;
    loggedIn = false;
    await refresh.click();
    await visible(login);
    require(!/63/.test(await $("#billed-total").textContent()), "A 401 did not clear billing data");
    require(await points.count() === 0 && await rows.count() === 0, "A 401 retained private history in DOM");
    require(!(await dashboard.textContent()).includes(account), "A 401 retained account identity");

    await submit(password);
    await shows($("#remaining"), /120/, "Could not log back in after expiry");
    await logout.click();
    await visible(login);
    require(requests.login === 4 && requests.logout === 2, "Unexpected auth request count");
    require(csrfChecks.length > 0 && csrfChecks.every(Boolean), "A state-changing request omitted or reused stale CSRF");
    const storage = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }));
    require(!storage.includes(password) && !storage.includes("mock-session"), "Private authentication data entered web storage");
    return "PASS: 4 widths, login errors, safe model rendering, lazy history and races, chart/list selection, refresh/partial failure, refresh status, backfill, logout and 401 cleanup";
}
