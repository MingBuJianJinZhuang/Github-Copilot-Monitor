package io.github.mingbujianjinzhuang.copilotmonitor;

import java.net.URI;

public final class OriginTest {
    public static void main(String[] args) {
        URI base = MainActivity.parseHttps("https://monitor.example/usage");
        require(base != null, "valid deployment");
        require(MainActivity.parseHttps("http://monitor.example") == null, "cleartext");
        require(MainActivity.parseHttps("https://monitor.example@other.example") == null, "userinfo");
        require(MainActivity.parseHttps("file:///data/panel") == null, "local file");
        require(MainActivity.parseHttps("https://monitor.example:99999") == null, "invalid port");
        require(MainActivity.sameOrigin(base, MainActivity.parseHttps(
                "https://MONITOR.EXAMPLE:443/path?x=1")), "same HTTPS origin");
        require(!MainActivity.sameOrigin(base, MainActivity.parseHttps(
                "https://monitor.example:444/")), "different port");
        require(!MainActivity.sameOrigin(base, MainActivity.parseHttps(
                "https://monitor.example.other.example/")), "different host");
        URI cloud = MainActivity.parseHttps("https://sample.streamlit.app");
        URI handshake = MainActivity.parseHttps("https://share.streamlit.io/-/auth/app?state=test");
        require(MainActivity.streamlitHandshake(cloud, handshake), "Streamlit Cloud handshake");
        require(!MainActivity.streamlitHandshake(base, handshake), "unrelated origin");
        require(!MainActivity.streamlitHandshake(cloud,
                MainActivity.parseHttps("https://share.streamlit.io/-/auth/other")),
                "unrelated Streamlit path");
        require(MainActivity.isPanelScript(cloud, MainActivity.parseHttps(
                "https://sample.streamlit.app/~/+/static/js/PlotlyChart.hash.js")), "panel module");
        require(!MainActivity.isPanelScript(cloud, MainActivity.parseHttps(
                "https://other.streamlit.app/~/+/static/js/PlotlyChart.hash.js")), "cross-origin module");
        require(!MainActivity.isPanelScript(cloud, MainActivity.parseHttps(
                "https://sample.streamlit.app/~/+/static/js/style.css")), "not a JS module");
        require(MainActivity.parseHttps(null) == null, "initial WebView has no URL");
        System.out.println("HTTPS origin and panel asset checks passed");
    }

    private static void require(boolean ok, String name) {
        if (!ok) throw new AssertionError(name);
    }
}
