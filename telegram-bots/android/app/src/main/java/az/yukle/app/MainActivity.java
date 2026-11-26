package az.yukle.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.webkit.CookieManager;
import android.webkit.URLUtil;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;

/**
 * "Yüklə" — platformanın istifadəçi tətbiqi (/app) üçün Android qabığı.
 * Yükləmə serverdə gedir; hazır fayl Android-in yükləmə meneceri ilə Downloads qovluğuna saxlanılır.
 */
public class MainActivity extends Activity {
    private static final String PREFS = "yukle";
    private static final String KEY_SERVER = "server";
    private static final int ACCENT = Color.parseColor("#4F46E5");

    private FrameLayout root;
    private WebView web;
    private String server;
    private String pendingLink;  // "Paylaş" ilə gələn link — tətbiq açılanda yüklənir

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        root = new FrameLayout(this);
        setContentView(root);
        pendingLink = sharedLink(getIntent());
        server = getSharedPreferences(PREFS, MODE_PRIVATE).getString(KEY_SERVER, BuildConfig.DEFAULT_SERVER);
        if (server == null || server.isEmpty()) {
            showSetup(null);
        } else {
            showWeb();
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        String link = sharedLink(intent);
        if (link == null) return;
        if (web != null) {
            web.loadUrl(shareUrl(link));
        } else {
            pendingLink = link;
        }
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    // ------------------------------------------------------------------
    // Server ünvanı (ilk açılış)
    // ------------------------------------------------------------------
    private void showSetup(String error) {
        web = null;
        root.removeAllViews();
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(24), dp(48), dp(24), dp(24));

        TextView title = text("Yüklə", 28, true);
        title.setTextColor(ACCENT);
        box.addView(title);
        TextView sub = text("Video, musiqi və profil şəkli yüklə", 15, false);
        sub.setTextColor(Color.GRAY);
        sub.setPadding(0, dp(4), 0, dp(28));
        box.addView(sub);

        box.addView(text("Server ünvanı", 15, true));
        TextView help = text("Paneldə Tənzimləmələr → «İstifadəçi tətbiqi» bölməsindəki ünvanı yaz "
                + "(məs: 192.168.1.5:8080 və ya https://bot.example.com).", 13, false);
        help.setTextColor(Color.GRAY);
        help.setPadding(0, dp(4), 0, dp(10));
        box.addView(help);

        EditText input = new EditText(this);
        input.setHint("192.168.1.5:8080");
        input.setSingleLine(true);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        input.setImeOptions(EditorInfo.IME_ACTION_GO);
        if (server != null) input.setText(server);
        box.addView(input, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(56)));

        TextView err = text(error == null ? "" : error, 14, false);
        err.setTextColor(Color.parseColor("#DC2626"));
        err.setPadding(0, dp(8), 0, 0);
        box.addView(err);

        ProgressBar spinner = new ProgressBar(this);
        spinner.setVisibility(View.GONE);
        Button go = button("Qoşul");
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(54));
        lp.topMargin = dp(16);
        box.addView(go, lp);
        box.addView(spinner);

        Runnable connect = () -> {
            String url = normalize(input.getText().toString());
            if (url == null) {
                err.setText("Ünvanı yaz.");
                return;
            }
            go.setEnabled(false);
            spinner.setVisibility(View.VISIBLE);
            err.setText("");
            new Thread(() -> {
                String problem = check(url);
                runOnUiThread(() -> {
                    go.setEnabled(true);
                    spinner.setVisibility(View.GONE);
                    if (problem != null) {
                        err.setText(problem);
                        return;
                    }
                    server = url;
                    getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString(KEY_SERVER, url).apply();
                    showWeb();
                });
            }).start();
        };
        go.setOnClickListener(v -> connect.run());
        input.setOnEditorActionListener((v, actionId, event) -> {
            connect.run();
            return true;
        });
        root.addView(box);
    }

    /** "192.168.1.5:8080" → "http://192.168.1.5:8080" */
    static String normalize(String raw) {
        String url = raw == null ? "" : raw.trim();
        if (url.isEmpty()) return null;
        if (!url.startsWith("http://") && !url.startsWith("https://")) url = "http://" + url;
        while (url.endsWith("/")) url = url.substring(0, url.length() - 1);
        if (url.endsWith("/app")) url = url.substring(0, url.length() - 4);
        return url;
    }

    /** Server cavab verirmi? null — hər şey qaydasındadır, əks halda istifadəçiyə mesaj. */
    private static String check(String url) {
        try {
            HttpURLConnection conn = (HttpURLConnection) new URL(url + "/app/manifest.webmanifest").openConnection();
            conn.setConnectTimeout(8000);
            conn.setReadTimeout(8000);
            int code = conn.getResponseCode();
            conn.disconnect();
            if (code == 200) return null;
            return "Server cavab verdi, amma tətbiq tapılmadı (kod " + code + "). Panel yenilənibmi?";
        } catch (Exception e) {
            return "Serverə qoşulmaq olmadı. Ünvanı, Wi-Fi-ı və panelin işlədiyini yoxla.";
        }
    }

    // ------------------------------------------------------------------
    // Tətbiq (veb görünüş)
    // ------------------------------------------------------------------
    private void showWeb() {
        root.removeAllViews();
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(true);
        s.setUserAgentString(s.getUserAgentString() + " YukleApp/" + BuildConfig.VERSION_NAME);
        CookieManager.getInstance().setAcceptCookie(true);
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (uri.toString().startsWith(server)) return false;  // tətbiqin öz səhifələri
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));  // xarici link — brauzerdə
                } catch (Exception ignored) {
                }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    showOffline();
                }
            }
        });
        web.setDownloadListener((url, userAgent, contentDisposition, mimeType, length) ->
                download(url, userAgent, contentDisposition, mimeType));
        root.addView(web);
        String start = pendingLink != null ? shareUrl(pendingLink) : server + "/app/";
        pendingLink = null;
        web.loadUrl(start);
    }

    private void showOffline() {
        web = null;
        root.removeAllViews();
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(dp(28), dp(28), dp(28), dp(28));
        box.addView(text("📡", 48, false));
        TextView t = text("Serverə qoşulmaq olmadı", 20, true);
        t.setGravity(Gravity.CENTER);
        box.addView(t);
        TextView h = text(server + "\n\nİnternet / Wi-Fi bağlantısını və panelin kompüterdə işlədiyini yoxla.", 14, false);
        h.setTextColor(Color.GRAY);
        h.setGravity(Gravity.CENTER);
        h.setPadding(0, dp(8), 0, dp(20));
        box.addView(h);
        Button retry = button("Yenidən cəhd et");
        retry.setOnClickListener(v -> showWeb());
        box.addView(retry, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(52)));
        Button change = button("Server ünvanını dəyiş");
        change.setBackgroundColor(Color.TRANSPARENT);
        change.setTextColor(ACCENT);
        change.setOnClickListener(v -> showSetup(null));
        box.addView(change, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(52)));
        root.addView(box);
    }

    private String shareUrl(String link) {
        try {
            return server + "/app/share?text=" + URLEncoder.encode(link, "UTF-8");
        } catch (Exception e) {
            return server + "/app/";
        }
    }

    /** "Paylaş" ilə gələn mətndən link. */
    static String sharedLink(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) return null;
        String text = intent.getStringExtra(Intent.EXTRA_TEXT);
        return text == null || text.trim().isEmpty() ? null : text.trim();
    }

    // ------------------------------------------------------------------
    // Telefona yüklə → Downloads
    // ------------------------------------------------------------------
    private void download(String url, String userAgent, String contentDisposition, String mimeType) {
        try {
            String name = URLUtil.guessFileName(url, contentDisposition, mimeType);
            DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
            req.setMimeType(mimeType);
            String cookies = CookieManager.getInstance().getCookie(url);
            if (cookies != null) req.addRequestHeader("Cookie", cookies);
            req.addRequestHeader("User-Agent", userAgent);
            req.setTitle(name);
            req.setDescription("Yüklə");
            req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
                req.allowScanningByMediaScanner();  // qalereyada görünsün
            }
            DownloadManager dm = (DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE);
            dm.enqueue(req);
            Toast.makeText(this, "⬇️ Yüklənir: " + name + "\nDownloads qovluğuna saxlanılacaq", Toast.LENGTH_LONG).show();
        } catch (Exception e) {
            // Yükləmə meneceri işləmirsə (məs: köhnə telefonda icazə yoxdur) — brauzerdə aç
            new AlertDialog.Builder(this)
                    .setMessage("Faylı tətbiqdə saxlamaq olmadı. Brauzerdə açılsın?")
                    .setPositiveButton("Aç", (d, w) -> startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))))
                    .setNegativeButton("Ləğv et", null)
                    .show();
        }
    }

    // ------------------------------------------------------------------
    // Kiçik köməkçilər
    // ------------------------------------------------------------------
    private TextView text(String value, int sp, boolean bold) {
        TextView t = new TextView(this);
        t.setText(value);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(Color.parseColor("#111427"));
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    private Button button(String label) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        b.setTextColor(Color.WHITE);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(ACCENT);
        bg.setCornerRadius(dp(14));
        b.setBackground(bg);
        return b;
    }

    private int dp(int value) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, value, getResources().getDisplayMetrics());
    }
}
