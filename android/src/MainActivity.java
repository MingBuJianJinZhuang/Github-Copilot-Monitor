package io.github.mingbujianjinzhuang.copilotmonitor;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.webkit.ConsoleMessage;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.URI;
import java.nio.charset.StandardCharsets;

public final class MainActivity extends Activity {
    private static final String DEMO =
            "https://app-copilot-monitor-adymgqt4yvi8wh6gvawcc5.streamlit.app/";
    private static final String SERVER_KEY = "server";
    private static final int SURFACE = 0xFFF3F8F6;
    private static final int INK = 0xFF173D35;
    private static final int MUTED = 0xFF425D55;
    private static final int ACCENT = 0xFF17624F;
    private WebView web;
    private TextView status;
    private TextView siteLabel;
    private SharedPreferences preferences;
    private URI server;
    private boolean pageFailed;
    private boolean moduleFailed;
    private boolean moduleRetryUsed;
    private RememberedLogin rememberedLogin;
    private String loginScript;
    private int loginAttempt;
    private boolean resetLogout;

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        preferences = getPreferences(MODE_PRIVATE);
        rememberedLogin = new RememberedLogin(preferences);
        try (InputStream source = getAssets().open("remember-login.js")) {
            ByteArrayOutputStream script = new ByteArrayOutputStream();
            byte[] buffer = new byte[4096];
            for (int size; (size = source.read(buffer)) != -1;) {
                script.write(buffer, 0, size);
            }
            loginScript = new String(script.toByteArray(), StandardCharsets.UTF_8);
        } catch (java.io.IOException error) {
            loginScript = null;
        }

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.WHITE);
        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.VERTICAL);
        header.setPadding(dp(16), dp(8), dp(16), dp(8));
        header.setBackgroundColor(SURFACE);

        LinearLayout identity = new LinearLayout(this);
        identity.setGravity(android.view.Gravity.CENTER_VERTICAL);
        ImageView icon = new ImageView(this);
        icon.setImageResource(getApplicationInfo().icon);
        icon.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        identity.addView(icon, new LinearLayout.LayoutParams(dp(36), dp(36)));

        LinearLayout identityText = new LinearLayout(this);
        identityText.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams titleArea = new LinearLayout.LayoutParams(0, -2, 1);
        titleArea.setMarginStart(dp(10));
        identity.addView(identityText, titleArea);
        TextView title = new TextView(this);
        title.setText("Copilot 用量");
        title.setTextColor(INK);
        title.setTextSize(20);
        title.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        if (android.os.Build.VERSION.SDK_INT >= 28) title.setAccessibilityHeading(true);
        identityText.addView(title);
        siteLabel = new TextView(this);
        siteLabel.setText("未连接站点");
        siteLabel.setTextColor(MUTED);
        siteLabel.setTextSize(12);
        siteLabel.setMaxLines(1);
        siteLabel.setEllipsize(android.text.TextUtils.TruncateAt.END);
        identityText.addView(siteLabel);
        identity.addView(actionButton("站点", false, this::showSettings), new LinearLayout.LayoutParams(-2, -2));
        header.addView(identity, new LinearLayout.LayoutParams(-1, -2));

        LinearLayout actions = new LinearLayout(this);
        LinearLayout.LayoutParams actionRow = new LinearLayout.LayoutParams(-1, -2);
        actionRow.topMargin = dp(6);
        LinearLayout.LayoutParams firstAction = new LinearLayout.LayoutParams(0, -2, 1);
        firstAction.setMarginEnd(dp(8));
        actions.addView(actionButton("保持登录", true, this::showLoginSettings), firstAction);
        actions.addView(actionButton("重新加载", false, () -> {
            if (server == null) {
                showSettings();
                return;
            }
            moduleRetryUsed = false;
            if (pageFailed) web.loadUrl(server.toString());
            else web.reload();
        }), new LinearLayout.LayoutParams(0, -2, 1));
        header.addView(actions, actionRow);
        root.addView(header, new LinearLayout.LayoutParams(-1, -2));

        status = new TextView(this);
        status.setPadding(dp(16), dp(12), dp(16), dp(12));
        status.setTextColor(INK);
        status.setBackgroundColor(0xFFE3F1EB);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        root.addView(status);

        web = new WebView(this);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage message) {
                if (message.message().contains("Failed to fetch dynamically imported module")
                        && sameOrigin(server, parseHttps(web.getUrl()))) {
                    reportModuleFailure();
                    return true;
                }
                return false;
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                URI destination = parseHttps(request.getUrl().toString());
                if (sameOrigin(server, destination)
                        || (request.isForMainFrame() && streamlitHandshake(server, destination))) return false;
                if (request.isForMainFrame() && request.hasGesture()
                        && destination != null) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, request.getUrl()));
                    } catch (ActivityNotFoundException ignored) {
                        showStatus("没有可用的浏览器打开外部链接。");
                    }
                } else if (request.isForMainFrame()) {
                    pageFailed = true;
                    showStatus("已阻止跳转到其他站点，请检查配置的地址。");
                }
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap icon) {
                loginAttempt++;
                moduleFailed = false;
                if (sameOrigin(server, parseHttps(url))) {
                    pageFailed = false;
                    showStatus("正在连接 " + server.getHost() + "…");
                }
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (!pageFailed && sameOrigin(server, parseHttps(url))) {
                    if (!moduleFailed) status.setVisibility(View.GONE);
                    tryRememberedLogin(++loginAttempt, 80);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    pageFailed = true;
                    showStatus("无法连接面板。检查网络和站点地址，然后点重新加载。");
                } else if (isPanelScript(server, parseHttps(request.getUrl().toString()))) {
                    reportModuleFailure();
                }
            }

            @Override
            public void onReceivedSslError(WebView view, android.webkit.SslErrorHandler handler,
                                           android.net.http.SslError error) {
                handler.cancel();
                if (sameOrigin(server, parseHttps(error.getUrl()))) {
                    pageFailed = true;
                    showStatus("站点证书无法验证，连接已停止。");
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse error) {
                if (request.isForMainFrame()) {
                    pageFailed = true;
                    showStatus("面板返回 HTTP " + error.getStatusCode() + "。请检查部署状态。");
                } else if (isPanelScript(server, parseHttps(request.getUrl().toString()))) {
                    reportModuleFailure();
                }
            }
        });
        root.addView(web, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);

        URI saved = parseHttps(preferences.getString(SERVER_KEY, ""));
        if (saved == null) {
            showStatus("输入可信的 Copilot 面板地址即可开始。");
            showSettings();
        } else {
            loadServer(saved);
        }
    }

    private void reportModuleFailure() {
        if (isDestroyed() || pageFailed || moduleFailed) return;
        moduleFailed = true;
        if (!moduleRetryUsed && rememberedLogin.isSaved()) {
            moduleRetryUsed = true;
            showStatus("图表资源加载失败，正在重新加载…");
            web.post(() -> {
                if (!isDestroyed() && moduleFailed
                        && sameOrigin(server, parseHttps(web.getUrl()))) web.reload();
            });
        } else {
            showStatus("图表资源加载失败。可点重新加载重试。");
        }
    }

    static boolean isPanelScript(URI server, URI resource) {
        return sameOrigin(server, resource)
                && resource.getPath().contains("/static/js/")
                && resource.getPath().endsWith(".js");
    }

    private Button actionButton(String text, boolean primary, Runnable action) {
        Button button = new Button(this);
        button.setText(text);
        button.setTextColor(primary ? Color.WHITE : INK);
        button.setTextSize(14);
        button.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        button.setAllCaps(false);
        button.setMinHeight(dp(48));
        button.setMinimumHeight(dp(48));
        button.setMinWidth(dp(64));
        button.setPaddingRelative(dp(12), dp(4), dp(12), dp(4));
        GradientDrawable pill = new GradientDrawable();
        pill.setCornerRadius(dp(24));
        pill.setColor(primary ? ACCENT : Color.WHITE);
        if (!primary) pill.setStroke(dp(1), 0xFFB5CAC0);
        button.setBackground(new RippleDrawable(
                ColorStateList.valueOf(primary ? 0x33FFFFFF : 0x2217624F), pill, null));
        button.setStateListAnimator(null);
        button.setOnClickListener(view -> action.run());
        return button;
    }

    private void showSettings() {
        EditText address = new EditText(this);
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        address.setSingleLine(true);
        address.setText(server != null ? server.toString() : DEMO);
        address.setSelectAllOnFocus(true);
        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle("Copilot 面板地址")
                .setMessage("可使用项目示例或自己的 HTTPS 部署。GitHub Token 会交给所选服务器处理，请确认你信任这个站点。")
                .setView(address)
                .setNegativeButton("取消", null)
                .setPositiveButton("连接", null)
                .create();
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
            URI chosen = parseHttps(address.getText().toString().trim());
            if (chosen == null || chosen.getRawQuery() != null || chosen.getRawFragment() != null) {
                address.setError("请输入 HTTPS 面板地址，去掉查询参数和片段。");
                return;
            }
            if (server != null && !server.equals(chosen) && !rememberedLogin.forget()) {
                address.setError("无法清除原站点的登录，请重试。");
                return;
            }
            dialog.dismiss();
            if (server != null && !sameOrigin(server, chosen)) {
                web.stopLoading();
                web.clearHistory();
            }
            loadServer(chosen);
        });
    }

    private void showLoginSettings() {
        if (server == null) {
            showSettings();
            return;
        }
        if (loginScript == null) {
            showStatus("保持登录暂不可用。");
            return;
        }
        LinearLayout fields = new LinearLayout(this);
        fields.setOrientation(LinearLayout.VERTICAL);
        fields.setPadding(dp(24), 0, dp(24), 0);
        EditText account = new EditText(this);
        account.setHint("GitHub 用户名");
        account.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PERSON_NAME);
        account.setSingleLine(true);
        fields.addView(account);
        EditText token = new EditText(this);
        token.setHint("GitHub Personal Access Token");
        token.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        token.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        token.setSingleLine(true);
        fields.addView(token);
        AlertDialog.Builder builder = new AlertDialog.Builder(this)
                .setTitle("保持登录 · " + server.getHost())
                .setMessage(rememberedLogin.isSaved()
                        ? "已保存凭据，下次打开会自动提交。Token 失效时可在这里更新。"
                        : "尚未开启。保存后会在下次打开时自动登录。Token 加密保存在本机，仅用于当前面板。")
                .setView(fields)
                .setNegativeButton("取消", null)
                .setPositiveButton("保存并登录", null);
        if (rememberedLogin.isSaved()) {
            builder.setNeutralButton("退出并忘记", (dialog, which) -> {
                if (!rememberedLogin.forget()) {
                    showStatus("无法清除登录，请重试。");
                    return;
                }
                resetLogout = false;
                loadServer(server);
            });
        }
        AlertDialog dialog = builder.create();
        if (dialog.getWindow() != null) {
            dialog.getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        }
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
            String username = account.getText().toString().trim();
            String secret = token.getText().toString().trim();
            if (username.isEmpty() || secret.isEmpty()) {
                (username.isEmpty() ? account : token).setError("请填写此项。");
                return;
            }
            try {
                rememberedLogin.save(server.toString(), username, secret);
            } catch (Exception error) {
                token.setError("本机暂时无法加密保存登录。");
                return;
            }
            token.setText("");
            resetLogout = true;
            dialog.dismiss();
            loadServer(server);
        });
    }

    private void tryRememberedLogin(int attempt, int retries) {
        if (attempt != loginAttempt || isDestroyed() || loginScript == null
                || server == null || !rememberedLogin.isSaved()) return;
        String address = server.toString();
        web.evaluateJavascript(loginCall(address, "null", "null", resetLogout), result -> {
            if (attempt != loginAttempt || isDestroyed() || !rememberedLogin.isSaved()) return;
            if (!"\"wrong-page\"".equals(result)) resetLogout = false;
            if ("\"signed-out\"".equals(result)) {
                rememberedLogin.forget();
            } else if ("\"ready\"".equals(result)) {
                try {
                    JSONArray login = rememberedLogin.read(address);
                    web.evaluateJavascript(loginCall(address, JSONObject.quote(login.getString(0)),
                            JSONObject.quote(login.getString(1)), false), null);
                } catch (Exception error) {
                    showStatus("无法读取已保存的登录。请在站点设置中重新登录。");
                }
            } else if ("\"waiting\"".equals(result) && retries > 0) {
                web.postDelayed(() -> tryRememberedLogin(attempt, retries - 1), 750);
            }
        });
    }

    private String loginCall(String address, String username, String token, boolean reset) {
        return loginScript + "(" + JSONObject.quote(address) + "," + username + "," + token + "," + reset + ")";
    }

    private void loadServer(URI address) {
        loginAttempt++;
        moduleRetryUsed = false;
        server = address;
        preferences.edit().putString(SERVER_KEY, address.toString()).apply();
        siteLabel.setText(address.getHost());
        showStatus("正在连接 " + address.getHost() + "…");
        web.loadUrl(address.toString());
    }

    private void showStatus(String text) {
        status.setText(text);
        status.setVisibility(View.VISIBLE);
    }

    static URI parseHttps(String address) {
        if (address == null) return null;
        try {
            URI uri = URI.create(address);
            return "https".equalsIgnoreCase(uri.getScheme()) && uri.getHost() != null
                    && uri.getRawUserInfo() == null && uri.getPort() != 0
                    && uri.getPort() <= 65535 ? uri : null;
        } catch (IllegalArgumentException error) {
            return null;
        }
    }

    static boolean sameOrigin(URI first, URI second) {
        if (first == null || second == null) return false;
        int firstPort = first.getPort() == -1 ? 443 : first.getPort();
        int secondPort = second.getPort() == -1 ? 443 : second.getPort();
        return first.getHost().equalsIgnoreCase(second.getHost()) && firstPort == secondPort;
    }

    static boolean streamlitHandshake(URI server, URI destination) {
        return server != null && destination != null
                && server.getHost().toLowerCase(java.util.Locale.ROOT).endsWith(".streamlit.app")
                && sameOrigin(URI.create("https://share.streamlit.io"), destination)
                && "/-/auth/app".equals(destination.getRawPath());
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            web.stopLoading();
            if (web.getParent() instanceof LinearLayout) {
                ((LinearLayout) web.getParent()).removeView(web);
            }
            web.destroy();
        }
        super.onDestroy();
    }
}
