import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const script = readFileSync(new URL("../assets/remember-login.js", import.meta.url), "utf8");
const address = "https://panel.example/dashboard/";
const storage = new Map();
const setup = (url, ready = true, frame = null) => {
    class Element {}
    class Input extends Element {
        get value() { return this.current; }
        set value(value) { this.current = value; }
        dispatchEvent() {}
    }
    const account = new Input();
    const token = new Input();
    const submit = { textContent: "登录", isConnected: true, clicks: 0, click() { this.clicks++; } };
    const form = {
        querySelector(selector) { return selector.includes("password") ? token : account; },
        querySelectorAll() { return [submit]; },
    };
    let clicked;
    const context = vm.createContext({
        URL, location: new URL(url), Element, HTMLInputElement: Input, Event: class {},
        setTimeout: action => action(),
        localStorage: {
            getItem: key => storage.get(key),
            setItem: (key, value) => storage.set(key, value),
            removeItem: key => storage.delete(key),
        },
        document: {
            documentElement: { dataset: {} },
            addEventListener: (name, listener) => { clicked = listener; },
            querySelectorAll: selector => selector === "button" ? [] : selector === "iframe"
                ? frame ? [{contentWindow: frame.window}] : [] : ready ? [form] : [],
        },
    });
    context.window = context;
    const run = vm.runInContext(script, context);
    return {
        run, account, token, submit, window: context,
        signOut() {
            const target = new Element();
            target.closest = () => ({ textContent: "🚪 退出登录" });
            clicked({ target });
        },
    };
};

for (const url of ["https://other.example/dashboard", "https://panel.example/different", "http://panel.example/dashboard"]) {
    const bad = setup(url);
    assert.equal(bad.run(address, "example", "fake-token", false), "wrong-page");
    assert.equal(bad.token.value, undefined);
    assert.equal(bad.submit.clicks, 0);
}
assert.equal(setup(address, false).run(address, null, null, false), "waiting");
const panel = setup("https://panel.example/dashboard?remembered_username=example");
assert.equal(panel.run(address, null, null, false), "ready");
assert.equal(panel.token.value, undefined);
assert.equal(panel.run(address, "example", "fake-token", false), "submitted");
assert.equal(panel.token.value, "fake-token");
assert.equal(panel.submit.clicks, 1);
assert.equal(panel.run(address, "example", "fake-token", false), "already-attempted");
assert.equal(panel.submit.clicks, 1);
panel.signOut();
const restarted = setup(address);
assert.equal(restarted.run(address, "example", "fake-token", false), "signed-out");
assert.equal(restarted.token.value, undefined);
assert.equal(restarted.run(address, null, null, true), "ready");
const cloud = "https://panel.streamlit.app/";
const cloudFrame = setup(cloud + "~/+/");
const cloudApp = setup(cloud, false, cloudFrame);
assert.equal(cloudApp.run(cloud, "example", "fake-token", false), "submitted");
assert.equal(cloudFrame.submit.clicks, 1);
assert.equal(cloudApp.token.value, undefined);
const untrustedFrame = setup("https://other.streamlit.app/~/+/");
assert.equal(setup(cloud, false, untrustedFrame).run(
    cloud, "example", "fake-token", false), "waiting");
assert.equal(untrustedFrame.token.value, undefined);
const unusualPath = setup(cloud + "other/");
assert.equal(setup(cloud, false, unusualPath).run(
    cloud, "example", "fake-token", false), "waiting");
assert.equal(unusualPath.token.value, undefined);
console.log("Remembered login: trusted page and Cloud frame, single submit, opt-out passed");
