package az.yukle.app;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.Dialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.webkit.CookieManager;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.Locale;
import java.util.regex.Pattern;

/**
 * «Yüklə» — video, musiqi, profil şəkli. Server lazım deyil: hər şey telefonun özündə yüklənir.
 */
public class MainActivity extends Activity implements Jobs.Listener {
    private static final int ACCENT = Color.parseColor("#4F46E5");
    private static final int ACCENT_2 = Color.parseColor("#7C3AED");
    private static final int OK = Color.parseColor("#059669");
    private static final int BAD = Color.parseColor("#DC2626");
    private static final int REQ_STORAGE = 7;

    private static final String[][] TABS = {
            {"video", "🎬", "Video", "YouTube, TikTok (logosuz), Instagram, Facebook, X və 1000+ saytdan video linkini yapışdır.",
                    "https://youtu.be/…"},
            {"music", "🎵", "Musiqi", "YouTube mahnı və ya pleylist linki — MP3 kimi yüklənəcək.", "https://youtube.com/watch?v=…"},
            {"avatar", "🖼️", "Avatar", "Instagram / TikTok profil linki və ya @istifadəçi_adı — profil şəkli HD keyfiyyətdə.",
                    "@istifadeci_adi və ya profil linki"},
    };

    private boolean dark;
    private int bg, card, text, muted, border;
    private String tab = "video", platform = "instagram";
    private Button[] tabButtons = new Button[3];
    private TextView hint, statusTitle, statusText, note;
    private EditText input;
    private CheckBox story;
    private LinearLayout platforms, status, results;
    private Button igButton, ttButton, go, igLogin;
    private ProgressBar bar;
    private Runnable pendingStart;
    private Jobs.Job shown;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        dark = (getResources().getConfiguration().uiMode & android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                == android.content.res.Configuration.UI_MODE_NIGHT_YES;
        bg = Color.parseColor(dark ? "#0C0E18" : "#F4F5FB");
        card = Color.parseColor(dark ? "#151828" : "#FFFFFF");
        text = Color.parseColor(dark ? "#ECEEF7" : "#111427");
        muted = Color.parseColor(dark ? "#9097AE" : "#687089");
        border = Color.parseColor(dark ? "#262A3D" : "#E2E5F0");
        getWindow().setStatusBarColor(ACCENT);
        setContentView(build());
        tab = prefs().getString("tab", "video");
        setTab(tab);
        setPlatform("instagram");
        Jobs.maybeUpdate(this, false);
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);  // fonda yükləmə bildirişi
        }
        handleShare(getIntent());
    }

    @Override
    protected void onResume() {
        super.onResume();
        Jobs.addListener(this);
        refreshLogin();
        Jobs.Job job = Jobs.current();
        if (job != null) onJob(job);
    }

    @Override
    protected void onPause() {
        Jobs.removeListener(this);
        super.onPause();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        handleShare(intent);
    }

    /** YouTube / TikTok / Instagram: Paylaş → Yüklə */
    private void handleShare(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) return;
        String shared = intent.getStringExtra(Intent.EXTRA_TEXT);
        if (shared == null || shared.trim().isEmpty()) return;
        String link = Jobs.link(shared);
        input.setText(link != null ? link : shared.trim());
        String guessed = guessTab(input.getText().toString());
        if (guessed != null) setTab(guessed);
        intent.setAction(null);  // ekran dönəndə təkrar başlamasın
        start();
    }

    // ------------------------------------------------------------------
    // Ekran
    // ------------------------------------------------------------------
    private View build() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(bg);

        // başlıq
        LinearLayout top = new LinearLayout(this);
        top.setGravity(Gravity.CENTER_VERTICAL);
        top.setPadding(dp(16), dp(14), dp(8), dp(14));
        top.setBackground(new GradientDrawable(GradientDrawable.Orientation.TL_BR, new int[]{ACCENT, ACCENT_2}));
        ImageView logo = new ImageView(this);
        logo.setImageResource(R.mipmap.ic_launcher);
        top.addView(logo, new LinearLayout.LayoutParams(dp(42), dp(42)));
        LinearLayout brand = new LinearLayout(this);
        brand.setOrientation(LinearLayout.VERTICAL);
        brand.setPadding(dp(12), 0, 0, 0);
        TextView name = label("Yüklə", 19, true, Color.WHITE);
        TextView sub = label("Video · Musiqi · Profil şəkli", 13, false, Color.parseColor("#DDE0FF"));
        brand.addView(name);
        brand.addView(sub);
        top.addView(brand, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        Button menu = new Button(this);
        menu.setText("⋮");
        menu.setTextColor(Color.WHITE);
        menu.setTextSize(TypedValue.COMPLEX_UNIT_SP, 22);
        menu.setBackgroundColor(Color.TRANSPARENT);
        menu.setOnClickListener(this::showMenu);
        top.addView(menu, new LinearLayout.LayoutParams(dp(48), dp(48)));
        page.addView(top);

        // bölmələr
        LinearLayout tabs = new LinearLayout(this);
        tabs.setPadding(dp(10), dp(8), dp(10), dp(8));
        for (int i = 0; i < TABS.length; i++) {
            Button b = new Button(this);
            b.setAllCaps(false);
            b.setText(TABS[i][1] + "\n" + TABS[i][2]);
            b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
            String key = TABS[i][0];
            b.setOnClickListener(v -> setTab(key));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(64), 1);
            lp.setMargins(dp(3), 0, dp(3), 0);
            tabs.addView(b, lp);
            tabButtons[i] = b;
        }
        page.addView(tabs);

        ScrollView scroll = new ScrollView(this);
        LinearLayout main = new LinearLayout(this);
        main.setOrientation(LinearLayout.VERTICAL);
        main.setPadding(dp(14), dp(6), dp(14), dp(30));
        scroll.addView(main);
        page.addView(scroll, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));

        // forma
        LinearLayout form = card();
        hint = label("", 14, false, muted);
        hint.setPadding(0, 0, 0, dp(12));
        form.addView(hint);
        platforms = new LinearLayout(this);
        platforms.setGravity(Gravity.CENTER_VERTICAL);
        platforms.setPadding(0, 0, 0, dp(10));
        igButton = chip("Instagram", v -> setPlatform("instagram"));
        ttButton = chip("TikTok", v -> setPlatform("tiktok"));
        platforms.addView(igButton);
        platforms.addView(ttButton);
        story = new CheckBox(this);
        story.setText("📖 Story-lər");
        story.setTextColor(text);
        LinearLayout.LayoutParams sp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1);
        story.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        platforms.addView(story, sp);
        form.addView(platforms);

        // Instagram hesabsız sorğuları tez limitləyir — giriş düyməsi görünən yerdə olsun
        igLogin = new Button(this);
        igLogin.setText("🔑  Instagram ilə daxil ol — limit az, Full HD və story");
        igLogin.setAllCaps(false);
        igLogin.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        igLogin.setTextColor(ACCENT);
        igLogin.setBackground(round(card, ACCENT, 12));
        igLogin.setOnClickListener(v -> instagramLogin());
        LinearLayout.LayoutParams lp2 = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(44));
        lp2.bottomMargin = dp(10);
        form.addView(igLogin, lp2);

        LinearLayout row = new LinearLayout(this);
        input = new EditText(this);
        input.setSingleLine(true);
        input.setTextColor(text);
        input.setHintTextColor(muted);
        input.setImeOptions(EditorInfo.IME_ACTION_GO);
        input.setOnEditorActionListener((v, id, e) -> {
            start();
            return true;
        });
        input.setBackground(round(bg, border, 14));
        input.setPadding(dp(14), 0, dp(14), 0);
        row.addView(input, new LinearLayout.LayoutParams(0, dp(52), 1));
        Button paste = new Button(this);
        paste.setText("📋");
        paste.setBackground(round(bg, border, 14));
        paste.setOnClickListener(v -> paste());
        LinearLayout.LayoutParams pp = new LinearLayout.LayoutParams(dp(52), dp(52));
        pp.leftMargin = dp(8);
        row.addView(paste, pp);
        form.addView(row);

        go = new Button(this);
        go.setText("⬇️  Yüklə");
        go.setAllCaps(false);
        go.setTextColor(Color.WHITE);
        go.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        go.setTypeface(Typeface.DEFAULT_BOLD);
        GradientDrawable g = new GradientDrawable(GradientDrawable.Orientation.TL_BR, new int[]{ACCENT, ACCENT_2});
        g.setCornerRadius(dp(14));
        go.setBackground(g);
        go.setOnClickListener(v -> start());
        LinearLayout.LayoutParams gp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(54));
        gp.topMargin = dp(12);
        form.addView(go, gp);
        main.addView(form);

        // vəziyyət
        status = card();
        statusTitle = label("", 16, true, text);
        statusText = label("", 14, false, muted);
        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(100);
        status.addView(statusTitle);
        status.addView(statusText);
        status.addView(bar, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(16)));
        status.setVisibility(View.GONE);
        main.addView(status);

        note = label("", 14, false, muted);
        note.setPadding(dp(4), 0, dp(4), dp(10));
        note.setVisibility(View.GONE);
        main.addView(note);
        results = new LinearLayout(this);
        results.setOrientation(LinearLayout.VERTICAL);
        main.addView(results);

        TextView foot = label("Fayllar telefonun qalereyasına (Movies/Yüklə, Pictures/Yüklə) və Musiqi/Yüklə qovluğuna "
                + "saxlanılır. YouTube, TikTok, Instagram-da «Paylaş → Yüklə» seçsən, link özü gələcək.", 13, false, muted);
        foot.setGravity(Gravity.CENTER);
        foot.setPadding(dp(8), dp(20), dp(8), 0);
        main.addView(foot);
        return page;
    }

    private void setTab(String key) {
        tab = key;
        for (int i = 0; i < TABS.length; i++) {
            boolean on = TABS[i][0].equals(key);
            tabButtons[i].setBackground(round(on ? (dark ? Color.parseColor("#24264A") : Color.parseColor("#EEF0FF")) : bg,
                    on ? (dark ? Color.parseColor("#24264A") : Color.parseColor("#EEF0FF")) : bg, 14));
            tabButtons[i].setTextColor(on ? ACCENT : muted);
            if (on) {
                hint.setText(TABS[i][3]);
                input.setHint(TABS[i][4]);
            }
        }
        input.setInputType("avatar".equals(key) ? InputType.TYPE_CLASS_TEXT
                : InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        platforms.setVisibility("avatar".equals(key) ? View.VISIBLE : View.GONE);
        prefs().edit().putString("tab", key).apply();
        refreshLogin();
    }

    private void refreshLogin() {
        if (igLogin == null) return;
        boolean show = "avatar".equals(tab) && "instagram".equals(platform) && instagramCookies() == null;
        igLogin.setVisibility(show ? View.VISIBLE : View.GONE);
    }

    private void setPlatform(String p) {
        platform = p;
        styleChip(igButton, "instagram".equals(p));
        styleChip(ttButton, "tiktok".equals(p));
        story.setVisibility("instagram".equals(p) ? View.VISIBLE : View.INVISIBLE);
        refreshLogin();
    }

    /** Linkə görə doğru bölmə (məs: TikTok profili → Avatar). */
    private String guessTab(String value) {
        String t = value.trim().toLowerCase(Locale.ROOT);
        if (t.isEmpty()) return null;
        if (t.contains("music.youtube.com")) return "music";
        if (t.contains("instagram.com/stories/")) {
            setPlatform("instagram");
            story.setChecked(true);
            return "avatar";
        }
        if (Pattern.compile("tiktok\\.com/@[^/?]+/?($|\\?)").matcher(t).find()) {
            setPlatform("tiktok");
            return "avatar";
        }
        if (Pattern.compile("instagram\\.com/(?!p/|reel|reels/|tv/|stories/)[^/?]+/?($|\\?)").matcher(t).find()) {
            setPlatform("instagram");
            return "avatar";
        }
        if (t.matches("@?[a-z0-9._]{2,30}")) return "avatar";
        if (t.startsWith("http") && "avatar".equals(tab)) return "video";
        return null;
    }

    private void paste() {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        ClipData clip = cm == null ? null : cm.getPrimaryClip();
        if (clip == null || clip.getItemCount() == 0) {
            toast("Buferdə link yoxdur.");
            return;
        }
        CharSequence value = clip.getItemAt(0).coerceToText(this);
        if (value == null) return;
        String link = Jobs.link(value.toString());
        input.setText(link != null ? link : value.toString().trim());
        String guessed = guessTab(input.getText().toString());
        if (guessed != null) setTab(guessed);
    }

    // ------------------------------------------------------------------
    // Yükləmə
    // ------------------------------------------------------------------
    private void start() {
        String value = input.getText().toString().trim();
        if (value.isEmpty()) {
            input.requestFocus();
            return;
        }
        String guessed = guessTab(value);
        if (guessed != null && !guessed.equals(tab)) setTab(guessed);
        if (Saver.needsStoragePermission()
                && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            pendingStart = this::start;
            requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, REQ_STORAGE);
            return;
        }
        try {
            results.removeAllViews();
            note.setVisibility(View.GONE);
            Jobs.start(this, tab, value, platform, "avatar".equals(tab) && story.isChecked(), instagramCookies());
        } catch (Social.UserError e) {
            showStatus("Alınmadı", e.getMessage(), true, -1);
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        if (requestCode != REQ_STORAGE) return;
        Runnable next = pendingStart;
        pendingStart = null;
        if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            if (next != null) next.run();
        } else {
            showStatus("İcazə lazımdır", "Faylı telefona saxlamaq üçün yaddaş icazəsi ver.", true, -1);
        }
    }

    @Override
    public void onJob(Jobs.Job job) {
        go.setEnabled(!job.running);
        go.setAlpha(job.running ? 0.55f : 1f);
        if (job.running) {
            showStatus("Yüklənir…", job.message, false, job.progress);
        } else if (job.error != null) {
            showStatus("Alınmadı", job.error, true, -1);
        } else {
            status.setVisibility(View.GONE);
        }
        if (job.note != null && !job.running) {
            note.setText(job.note);
            note.setVisibility(View.VISIBLE);
        }
        if (shown != job || results.getChildCount() != job.results.size()) {
            shown = job;
            results.removeAllViews();
            for (Jobs.Result r : Jobs.snapshot(job)) results.addView(resultCard(r));
        }
    }

    private void showStatus(String title, String message, boolean error, float progress) {
        status.setVisibility(View.VISIBLE);
        status.setBackground(round(error ? (dark ? Color.parseColor("#3A1D24") : Color.parseColor("#FDEEEE")) : card,
                error ? BAD : border, 18));
        statusTitle.setText(title);
        statusTitle.setTextColor(error ? BAD : text);
        statusText.setText(message == null ? "" : message);
        bar.setVisibility(error ? View.GONE : View.VISIBLE);
        bar.setIndeterminate(progress < 0);
        if (progress >= 0) bar.setProgress((int) progress);
    }

    private View resultCard(Jobs.Result r) {
        LinearLayout c = card();
        if ("image".equals(r.kind)) {
            ImageView img = new ImageView(this);
            img.setAdjustViewBounds(true);
            img.setMaxHeight(dp(420));
            img.setScaleType(ImageView.ScaleType.FIT_CENTER);
            img.setImageURI(r.uri);
            LinearLayout.LayoutParams ip = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT);
            ip.bottomMargin = dp(10);
            c.addView(img, ip);
        }
        String icon = "video".equals(r.kind) ? "🎬 " : "audio".equals(r.kind) ? "🎵 " : "";
        c.addView(label(icon + r.title, 16, true, text));
        c.addView(label(Jobs.sizeText(r.size), 13, false, muted));
        LinearLayout row = new LinearLayout(this);
        row.setPadding(0, dp(10), 0, 0);
        Button open = filled("▶  Aç", OK);
        open.setOnClickListener(v -> {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(r.uri, r.mime)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
            } catch (Exception e) {
                toast("Bu faylı açacaq tətbiq tapılmadı.");
            }
        });
        Button share = filled("📤  Paylaş", ACCENT);
        share.setOnClickListener(v -> startActivity(Intent.createChooser(new Intent(Intent.ACTION_SEND)
                .setType(r.mime).putExtra(Intent.EXTRA_STREAM, r.uri)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), "Paylaş")));
        row.addView(open, new LinearLayout.LayoutParams(0, dp(46), 1));
        LinearLayout.LayoutParams sp = new LinearLayout.LayoutParams(0, dp(46), 1);
        sp.leftMargin = dp(8);
        row.addView(share, sp);
        c.addView(row);
        return c;
    }

    // ------------------------------------------------------------------
    // Menyu: Instagram, yeniləmə
    // ------------------------------------------------------------------
    private void showMenu(View anchor) {
        PopupMenu m = new PopupMenu(this, anchor);
        boolean logged = instagramCookies() != null;
        m.getMenu().add(0, 1, 0, logged ? "Instagram hesabından çıx" : "Instagram ilə daxil ol (HD şəkil, story)");
        m.getMenu().add(0, 2, 1, "Yükləyicini yenilə (yt-dlp)");
        m.getMenu().add(0, 3, 2, "Haqqında");
        m.setOnMenuItemClickListener(item -> {
            if (item.getItemId() == 1) {
                if (logged) {
                    CookieManager.getInstance().removeAllCookies(v -> refreshLogin());
                    toast("Instagram hesabından çıxıldı");
                } else {
                    instagramLogin();
                }
            } else if (item.getItemId() == 2) {
                Jobs.maybeUpdate(this, true);
                toast("Yükləyici fonda yenilənir…");
            } else {
                new AlertDialog.Builder(this).setTitle("Yüklə")
                        .setMessage("Versiya " + BuildConfig.VERSION_NAME + "\nyt-dlp " + Jobs.ytdlpVersion(this)
                                + "\n\nHər şey telefonda yüklənir — server lazım deyil.\n"
                                + "Instagram hesabı yalnız bu telefonda saxlanılır.")
                        .setPositiveButton("Bağla", null).show();
            }
            return true;
        });
        m.show();
    }

    /** Instagram-a daxil olunubsa kukilər (sessionid), yoxdursa null. */
    private String instagramCookies() {
        String c = CookieManager.getInstance().getCookie("https://www.instagram.com");
        return c != null && c.contains("sessionid=") ? c : null;
    }

    private void instagramLogin() {
        Dialog d = new Dialog(this, android.R.style.Theme_Material_Light_NoActionBar);
        FrameLayout box = new FrameLayout(this);
        WebView web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                if (instagramCookies() != null && d.isShowing()) {
                    CookieManager.getInstance().flush();
                    Social.clearCooldowns();  // hesabla sorğular ayrı limitlənir
                    d.dismiss();
                    refreshLogin();
                    toast("✅ Instagram hesabı qoşuldu — HD şəkil və story-lər açıqdır");
                }
            }
        });
        box.addView(web);
        Button close = filled("✕", Color.parseColor("#80000000"));
        close.setOnClickListener(v -> d.dismiss());
        FrameLayout.LayoutParams cp = new FrameLayout.LayoutParams(dp(44), dp(44), Gravity.TOP | Gravity.END);
        cp.setMargins(0, dp(8), dp(8), 0);
        box.addView(close, cp);
        d.setContentView(box);
        d.setOnDismissListener(x -> web.destroy());
        d.show();
        web.loadUrl("https://www.instagram.com/accounts/login/");
        toast("Öz Instagram hesabınla daxil ol — hesab yalnız bu telefonda saxlanılır");
    }

    // ------------------------------------------------------------------
    // Köməkçilər
    // ------------------------------------------------------------------
    private SharedPreferences prefs() {
        return getSharedPreferences("yukle", MODE_PRIVATE);
    }

    private LinearLayout card() {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        c.setPadding(dp(16), dp(16), dp(16), dp(16));
        c.setBackground(round(card, border, 18));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(14);
        c.setLayoutParams(lp);
        return c;
    }

    private Button chip(String value, View.OnClickListener l) {
        Button b = new Button(this);
        b.setText(value);
        b.setAllCaps(false);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        b.setOnClickListener(l);
        b.setMinWidth(0);
        b.setMinimumWidth(0);
        b.setPadding(dp(14), 0, dp(14), 0);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(38));
        lp.rightMargin = dp(8);
        b.setLayoutParams(lp);
        return b;
    }

    private void styleChip(Button b, boolean on) {
        b.setBackground(round(on ? (dark ? Color.parseColor("#24264A") : Color.parseColor("#EEF0FF")) : card,
                on ? ACCENT : border, 999));
        b.setTextColor(on ? ACCENT : muted);
    }

    private Button filled(String value, int color) {
        Button b = new Button(this);
        b.setText(value);
        b.setAllCaps(false);
        b.setTextColor(Color.WHITE);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(12));
        b.setBackground(g);
        return b;
    }

    private TextView label(String value, int sp, boolean bold, int color) {
        TextView t = new TextView(this);
        t.setText(value);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(color);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    private GradientDrawable round(int fill, int stroke, int radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(fill);
        g.setStroke(dp(1), stroke);
        g.setCornerRadius(dp(Math.min(radiusDp, 100)));
        return g;
    }

    private void toast(String message) {
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
    }

    private int dp(int value) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, value, getResources().getDisplayMetrics());
    }
}
