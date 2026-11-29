(function (address, account, token, resetLogout) {
    const panel = new URL(address);
    const route = path => path.replace(/\/+$/, "") || "/";
    if (location.origin !== panel.origin || route(location.pathname) !== route(panel.pathname)) {
        return "wrong-page";
    }

    let app = window;
    let doc = document;
    if (panel.hostname.endsWith(".streamlit.app") && route(panel.pathname) === "/") {
        for (const frame of document.querySelectorAll("iframe")) {
            try {
                const candidate = frame.contentWindow;
                if (candidate.location.origin === panel.origin && route(candidate.location.pathname) === "/~/+") {
                    app = candidate;
                    doc = candidate.document;
                    break;
                }
            } catch (error) {
                // The login form is only in the same-origin Streamlit app frame.
            }
        }
    }

    const key = "copilot-monitor-signed-out:" + route(panel.pathname);
    try {
        if (resetLogout) localStorage.removeItem(key);
        if (localStorage.getItem(key)) return "signed-out";
        if (doc.documentElement.dataset.copilotLoginWatch !== key) {
            doc.documentElement.dataset.copilotLoginWatch = key;
            doc.addEventListener("click", event => {
                const button = event.target instanceof app.Element && event.target.closest("button");
                if (button && button.textContent.includes("退出登录")) {
                    localStorage.setItem(key, "1");
                }
            }, true);
        }
    } catch (error) {
        return "unavailable";
    }

    if (Array.from(doc.querySelectorAll("button")).some(button => button.textContent.includes("退出登录"))) {
        return "already-signed-in";
    }
    if (doc.documentElement.dataset.copilotLoginAttempt) return "already-attempted";

    const forms = doc.querySelectorAll('[data-testid="stForm"]');
    for (const form of forms) {
        const userInput = form.querySelector('input[type="text"]');
        const tokenInput = form.querySelector('input[type="password"]');
        const submit = Array.from(form.querySelectorAll("button"))
            .find(button => button.textContent.trim() === "登录");
        if (!userInput || !tokenInput || !submit || submit.disabled) continue;
        if (account === null) return "ready";

        doc.documentElement.dataset.copilotLoginAttempt = "1";
        const setInput = Object.getOwnPropertyDescriptor(app.HTMLInputElement.prototype, "value").set;
        setInput.call(userInput, account);
        userInput.dispatchEvent(new app.Event("input", { bubbles: true }));
        setInput.call(tokenInput, token);
        tokenInput.dispatchEvent(new app.Event("input", { bubbles: true }));
        setTimeout(() => {
            if (location.origin === panel.origin && route(location.pathname) === route(panel.pathname)
                    && app.document === doc && submit.isConnected && !submit.disabled
                    && !localStorage.getItem(key)) submit.click();
        }, 75);
        return "submitted";
    }
    return "waiting";
})
