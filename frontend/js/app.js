(() => {
    const $ = id => document.getElementById(id);
    const monthStart = (date = new Date()) => new Date(date.getFullYear(), date.getMonth(), 1);
    const monthKey = date => date.getFullYear() + "-" + (date.getMonth() + 1);
    const number = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
    const dateTime = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
    const fmt = value => value == null ? "—" : number.format(value);
    const percentage = value => Math.max(0, Math.min(100, value));
    const tabs = [...document.querySelectorAll('[role="tab"]')];
    let month = monthStart(), activeTab = "overview", session = 0;
    let usagePending = false, logoutPending = false, refreshStatusJob = null;
    let historyJob = null, loadedMonth = "", days = [], selectedDate = "", backfillPending = false;

    function text(id, value) {
        $(id).textContent = value;
    }

    const statusTimers = new Map();

    function status(id, message = "", tone = "") {
        const node = $(id);
        const previousTimer = statusTimers.get(id);
        if (previousTimer) {
            clearTimeout(previousTimer);
            statusTimers.delete(id);
        }

        node.textContent = message;
        node.dataset.tone = tone;
        node.hidden = !message;

        // Keep progress messages visible; automatically dismiss final success/error notices.
        if (message && (tone === "success" || tone === "error")) {
            const timer = setTimeout(() => {
                if (node.textContent === message && node.dataset.tone === tone) {
                    node.hidden = true;
                }
                statusTimers.delete(id);
            }, 3000);
            statusTimers.set(id, timer);
        }
    }

    function element(tag, content = "", className = "") {
        const node = document.createElement(tag);
        if (className) node.className = className;
        node.textContent = content;
        return node;
    }

    const tokenLabels = [
        ["tokenInput", "输入 Token"], ["tokenOutput", "输出 Token"],
        ["tokenImageInput", "图像输入 Token"], ["tokenImageOutput", "图像输出 Token"],
        ["tokenCacheRead", "缓存读取 Token"], ["tokenCacheWrite", "缓存写入 Token"],
    ];
    let currentUsageModels = [];

    function renderTokenDetails() {
        const select = $("token-model-select");
        const previous = select.value;
        const models = currentUsageModels;
        if (select.options.length !== models.length ||
            models.some((model, index) => select.options[index]?.value !== model.name)) {
            select.replaceChildren(...models.map(model => {
                const option = element("option", model.name);
                option.value = model.name;
                return option;
            }));
        }
        const selected = models.find(model => model.name === (previous || select.value)) || models[0];
        if (selected) select.value = selected.name;
        const counts = selected?.token_counts || null;
        const hasAny = !!counts && tokenLabels.some(([key]) => counts[key] !== null && counts[key] !== undefined);
        $("token-empty").hidden = hasAny;
        text("token-empty", hasAny ? "" : "暂无 Token 数据。GitHub 账单接口从 2026 年 12 月起提供相关明细；缺失字段不会按 0 计算。");
        $("token-table-wrap").hidden = !hasAny;
        $("token-rows").replaceChildren(...tokenLabels.map(([key, label]) => {
            const row = element("tr");
            row.append(element("th", label), element("td",
                counts && counts[key] !== null && counts[key] !== undefined
                    ? new Intl.NumberFormat("zh-CN").format(counts[key]) : "暂无数据"));
            return row;
        }));
        select.disabled = models.length === 0;
    }

    function renderUsage(data) {
        const quota = data?.quota;
        text("remaining", quota ? fmt(quota.remaining_credits) : data ? "暂不可用" : "—");
        $("remaining").classList.toggle("is-unavailable", !!data && !quota);
        $("quota-note").hidden = !data || !!quota;
        text("quota-note", data && !quota ? "仍可查看本月账单和模型用量。" : "");
        text("used", fmt(quota?.used_credits));
        text("included", fmt(quota?.included_credits));
        const plan = quota ? [quota.plan, quota.account_status].filter(Boolean).join(" · ") : "";
        text("plan", plan);
        $("plan").hidden = !plan;
        $("quota-progress").hidden = !quota;
        $("progress-fill").value = percentage(quota?.used_percentage ?? 0);
        text("percent", quota ? fmt(quota.used_percentage) + "%" : "—");
        text("reset", quota?.reset_date || "—");
        text("remaining-time", quota?.remaining_time || "—");
        text("billed-total", fmt(data?.billed_credits));
        const timestamp = data?.updated_at ? new Date(data.updated_at) : null;
        text("updated", "最近更新：" + (timestamp && Number.isFinite(+timestamp) ? dateTime.format(timestamp) : "—"));

        const models = [...(data?.models ?? [])].sort((a, b) => b.billed_credits - a.billed_credits);
        currentUsageModels = models;
        window.renderModelCharts($("model-bar-chart"), $("model-pie-chart"), models);
        renderTokenDetails();
        $("models").replaceChildren(...models.map(model => {
            const row = element("li", "", "model-row");
            const meta = element("div", "", "model-meta");
            const value = element("strong", fmt(model.billed_credits) + " Credits");
            value.append(element("small", fmt(model.percentage) + "%"));
            meta.append(element("span", model.name), value);
            const bar = element("div", "", "bar");
            bar.setAttribute("aria-hidden", "true");
            const fill = element("span");
            fill.style.width = percentage(model.percentage) + "%";
            bar.append(fill);
            row.append(meta, bar);
            return row;
        }));
        text("models-empty", data ? "本月暂无模型用量记录。" : "等待用量数据。");
        $("models-empty").hidden = models.length > 0;
    }

    function selectDate(date) {
        const snapshot = days.find(day => day.record_date === date);
        selectedDate = snapshot?.record_date ?? "";
        for (const button of $("history-list").querySelectorAll("button")) {
            button.setAttribute("aria-pressed", String(button.dataset.recordDate === selectedDate));
        }
        renderUsageTrend($("history-chart"), {
            year: month.getFullYear(), month: month.getMonth() + 1,
            days, selectedDate, onSelect: selectDate,
        });
        const hasModelHistory = window.renderModelTrend($("model-history-chart"), {
            year: month.getFullYear(), month: month.getMonth() + 1, days,
        });
        $("model-history-card").hidden = !hasModelHistory;
        $("history-detail").hidden = !snapshot;
        text("detail-date", snapshot?.record_date ?? "");
        text("detail-total", snapshot ? "累计 " + fmt(snapshot.billed_credits) + " Gross Credits" : "");
        const models = [...(snapshot?.models ?? [])].sort((a, b) => b.billed_credits - a.billed_credits);
        $("detail-empty").hidden = !snapshot || models.length > 0;
        $("detail-models").replaceChildren(...models.map(model => {
            const item = element("li");
            item.append(element("span", model.name), element("strong", fmt(model.billed_credits)));
            return item;
        }));
    }

    function renderHistory(records, emptyMessage = "") {
        days = [...records].sort((a, b) => a.record_date.localeCompare(b.record_date));
        $("history-empty").hidden = !emptyMessage;
        text("history-empty", emptyMessage);
        $("history-list-panel").hidden = !days.length;
        $("history-list").replaceChildren(...days.map(day => {
            const item = element("li");
            const button = element("button", "", "history-row");
            button.type = "button";
            button.dataset.recordDate = day.record_date;
            button.setAttribute("aria-controls", "history-detail");
            button.append(element("span", day.record_date), element("span", fmt(day.billed_credits)));
            button.addEventListener("click", () => selectDate(day.record_date));
            item.append(button);
            return item;
        }));
        const stillSelected = days.some(day => day.record_date === selectedDate);
        selectDate(stillSelected ? selectedDate : days.at(-1)?.record_date);
    }

    function updateMonth() {
        text("history-month", month.getFullYear() + " 年 " + (month.getMonth() + 1) + " 月");
        $("next-month").disabled = month >= monthStart();
        const pastMonth = monthKey(month) !== monthKey(monthStart());
        $("backfill").hidden = pastMonth;
        $("backfill-feedback").hidden = pastMonth;
        $("prev-month").disabled = month.getFullYear() === 1 && month.getMonth() === 0;
    }

    function changeMonth(offset) {
        if ((offset > 0 && month >= monthStart()) || (offset < 0 && $("prev-month").disabled)) return;
        month = new Date(month);
        month.setMonth(month.getMonth() + offset);
        updateMonth();
        loadedMonth = "";
        renderHistory([]);
        void loadHistory();
    }

    async function loadHistory(force = false) {
        const key = monthKey(month);
        if (!force && (loadedMonth === key || historyJob?.key === key)) return;
        historyJob?.controller.abort();
        const job = { key, controller: new AbortController() };
        historyJob = job;
        $("retry-history").hidden = true;
        status("history-status", "正在读取历史…");
        try {
            const result = await CopilotAPI.history(month.getFullYear(), month.getMonth() + 1, job.controller.signal);
            if (historyJob !== job) return;
            const records = result.days ?? [];
            renderHistory(records, records.length ? "" : "这一个月还没有保存用量快照。");
            loadedMonth = key;
            status("history-status");
        } catch (error) {
            if (historyJob !== job) return;
            if (error.status === 401) {
                showLogin("登录已失效，请重新登录。");
                return;
            }
            loadedMonth = "";
            $("retry-history").hidden = false;
            status("history-status", "历史记录加载失败，请重试。", "error");
        } finally {
            if (historyJob === job) historyJob = null;
        }
    }

    function selectTab(tab, focus = false) {
        const nextView = tab.id.slice(4);
        const changed = nextView !== activeTab;
        activeTab = nextView;
        for (const candidate of tabs) {
            const selected = candidate === tab;
            candidate.setAttribute("aria-selected", String(selected));
            candidate.tabIndex = selected ? 0 : -1;
            $(candidate.getAttribute("aria-controls")).hidden = !selected;
        }
        if (changed) window.scrollTo(0, 0);
        if (focus) tab.focus();
        if (activeTab === "history") void loadHistory();
    }

    function refreshTime(value) {
        const date = value ? new Date(value) : null;
        return date && Number.isFinite(+date) ? dateTime.format(date) : "—";
    }

    function refreshResult(result, tone = "") {
        text("refresh-result", result);
        $("refresh-result").dataset.tone = tone;
    }

    function renderRefreshStatus(data) {
        const labels = { never: "尚未刷新", running: "正在刷新", success: "刷新成功", error: "刷新失败" };
        refreshResult(data ? (labels[data.result] ?? "状态暂不可用") : "等待状态", data?.result);
        text("last-refresh-at", refreshTime(data?.last_attempt_at));
        text("last-success-at", refreshTime(data?.last_success_at));
        text("next-refresh-at", data?.auto_enabled === false ? "未启用" : refreshTime(data?.next_refresh_at));
    }

    async function loadRefreshStatus(replace = false) {
        if (document.hidden || $("app-view").hidden || logoutPending) return;
        if (refreshStatusJob && !replace) return;
        refreshStatusJob?.abort();

        const job = new AbortController();
        refreshStatusJob = job;
        try {
            const data = await CopilotAPI.refreshStatus(job.signal);
            if (refreshStatusJob === job) renderRefreshStatus(data);
        } catch (error) {
            if (refreshStatusJob !== job) return;
            if (error.status === 401) showLogin("登录已失效，请重新登录。");
            else refreshResult("状态暂不可用", "error");
        } finally {
            if (refreshStatusJob === job) refreshStatusJob = null;
        }
    }

    function reloadHistoryMonth(key) {
        if (loadedMonth === key) loadedMonth = "";
        if (activeTab === "history" && monthKey(month) === key) {
            void loadHistory(true);
        } else if (historyJob?.key === key) {
            historyJob.controller.abort();
            historyJob = null;
        }
    }

    function updateActions() {
        $("refresh").disabled = usagePending || logoutPending;
        $("backfill").disabled = backfillPending || logoutPending;
        text("backfill", backfillPending ? "正在回填…" : "回填本月数据");
        $("logout").disabled = logoutPending;
    }

    async function backfillCurrentMonth() {
        const key = monthKey(monthStart());
        if (backfillPending || logoutPending || $("app-view").hidden || monthKey(month) !== key) return;
        const currentSession = session;
        backfillPending = true;
        updateActions();
        status("backfill-status", "正在读取本月截至昨天的账单数据…");
        try {
            const result = await CopilotAPI.backfill();
            if (session !== currentSession) return;
            if (result.days_saved > 0) {
                status("backfill-status", "已补齐或修复 " + result.days_saved + " 天的账单历史。", "success");
            } else {
                status("backfill-status", result.days_checked ? "本月账单历史已齐全。" : "本月还没有可回填的日期。");
            }
            if (result.days_checked) reloadHistoryMonth(key);
        } catch (error) {
            if (session !== currentSession) return;
            if (error.status === 401) {
                showLogin("登录已失效，请重新登录。");
                return;
            }
            const message = error.status === 409 ? "已有回填正在进行，请稍后重试。"
                : error.status === 502 ? "未取齐 GitHub 账单数据，本次未写入。请稍后重试。"
                    : "回填失败，请检查服务配置或稍后重试。";
            status("backfill-status", message, "error");
        } finally {
            if (session === currentSession) {
                backfillPending = false;
                updateActions();
            }
        }
    }

    async function loadUsage(force = false) {
        if (usagePending || logoutPending || $("app-view").hidden) return;
        const currentSession = session;
        usagePending = true;
        updateActions();
        if (force) {
            refreshStatusJob?.abort();
            refreshStatusJob = null;
            text("refresh-label", "刷新中");
            refreshResult("正在刷新", "running");
        }
        status("usage-status", force ? "正在从 GitHub 刷新并保存快照…" : "正在读取当前用量…");
        try {
            const data = await (force ? CopilotAPI.refresh() : CopilotAPI.usage());
            if (session !== currentSession) return;
            renderUsage(data);
            status("usage-status", force ? "用量已更新，快照已保存。" : "", "success");
            if (force) reloadHistoryMonth(monthKey(monthStart()));
        } catch (error) {
            if (session !== currentSession) return;
            if (error.status === 401) {
                showLogin("登录已失效，请重新登录。");
                return;
            }
            const message = error.status === 409
                ? "已有刷新正在进行，请稍后重试。"
                : force ? "刷新失败，请检查网络或稍后重试。" : "当前用量加载失败，请点刷新重试。";
            status("usage-status", message, "error");
        } finally {
            if (session === currentSession) {
                usagePending = false;
                text("refresh-label", "刷新");
                updateActions();
                if (force) void loadRefreshStatus(true);
            }
        }
    }

    function showLogin(message = "") {
        session++;
        refreshStatusJob?.abort();
        refreshStatusJob = null;
        renderRefreshStatus(null);
        historyJob?.controller.abort();
        historyJob = null;
        loadedMonth = "";
        usagePending = logoutPending = backfillPending = false;
        $("app-view").hidden = true;
        $("boot-view").hidden = true;
        $("login-view").hidden = false;
        $("password").value = "";
        text("account", "");
        text("refresh-label", "刷新");
        renderUsage(null);
        renderHistory([]);
        for (const id of ["usage-status", "history-status", "backfill-status", "session-status"]) status(id);
        status("login-error", message, "error");
        updateActions();
    }

    function showApp(username) {
        session++;
        $("boot-view").hidden = true;
        $("login-view").hidden = true;
        $("app-view").hidden = false;
        text("account", username ?? "");
        month = monthStart();
        updateMonth();
        selectTab(tabs[0]);
        void loadUsage();
        void loadRefreshStatus();
    }

    async function checkSession() {
        $("retry-session").hidden = true;
        text("boot-status", "正在检查登录状态…");
        try {
            const me = await CopilotAPI.me();
            if (me.authenticated) showApp(me.username);
            else showLogin();
        } catch (error) {
            if (error.status === 401) showLogin();
            else {
                text("boot-status", "无法检查登录状态，请检查网络后重试。");
                $("retry-session").hidden = false;
            }
        }
    }

    $("retry-session").addEventListener("click", checkSession);
    $("login-form").addEventListener("submit", async event => {
        event.preventDefault();
        const button = event.currentTarget.querySelector("button");
        if (button.disabled) return;
        button.disabled = true;
        const password = $("password").value;
        $("password").value = "";
        button.textContent = "登录中…";
        status("login-error");
        try {
            const result = await CopilotAPI.login(password);
            showApp(result.username);
        } catch (error) {
            const message = error.status === 401 ? "应用密码不正确。"
                : error.status === 429 ? "登录尝试过于频繁，请稍后再试。"
                    : "暂时无法登录，请检查网络后重试。";
            status("login-error", message, "error");
        } finally {
            button.disabled = false;
            button.textContent = "登录";
        }
    });

    $("token-model-select").addEventListener("change", renderTokenDetails);
    $("refresh").addEventListener("click", () => loadUsage(true));
    $("logout").addEventListener("click", async () => {
        if (logoutPending) return;
        const currentSession = session;
        logoutPending = true;
        updateActions();
        status("session-status", "正在退出…");
        try {
            await CopilotAPI.logout();
            if (session === currentSession) showLogin();
        } catch (error) {
            if (session !== currentSession) return;
            if (error.status === 401) showLogin("登录已失效，请重新登录。");
            else status("session-status", "退出失败，请重试。", "error");
        } finally {
            if (session === currentSession) {
                logoutPending = false;
                updateActions();
            }
        }
    });

    $("prev-month").addEventListener("click", () => changeMonth(-1));
    $("next-month").addEventListener("click", () => changeMonth(1));
    $("retry-history").addEventListener("click", () => loadHistory(true));
    $("backfill").addEventListener("click", backfillCurrentMonth);
    tabs.forEach((tab, index) => {
        tab.addEventListener("click", () => selectTab(tab));
        tab.addEventListener("keydown", event => {
            const next = { ArrowLeft: (index + tabs.length - 1) % tabs.length,
                ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1 }[event.key];
            if (next === undefined) return;
            event.preventDefault();
            selectTab(tabs[next], true);
        });
    });

    void checkSession();
    // Status is lightweight and only polled for a visible, signed-in dashboard.
    window.setInterval(() => void loadRefreshStatus(), 30 * 1000);
    document.addEventListener("visibilitychange", () => void loadRefreshStatus());
    // Keep an open dashboard in sync with the server-side hourly collection.
    window.setInterval(() => {
        if (!document.hidden && !$("app-view").hidden) void loadUsage(false);
    }, 60 * 60 * 1000);
    if ("serviceWorker" in navigator) {
        window.addEventListener("load", () => navigator.serviceWorker.register("/service-worker.js").catch(() => {}));
    }
})();
