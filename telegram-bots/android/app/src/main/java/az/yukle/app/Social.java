package az.yukle.app;

import android.util.Base64;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * TikTok və Instagram: profil şəkli (HD) və Instagram story-ləri — telefonun özündən.
 * Botdakı (avatar_bot, shared/instagram.py) üsulların Java versiyası.
 */
final class Social {
    static final String DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            + "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
    private static final String IG_WEB_APP_ID = "936619743392459";
    private static final String IG_IPHONE_UA = "Instagram 361.0.0.35.82 (iPad13,8; iOS 18_0; en_US; en-US; "
            + "scale=2.00; 2048x2732; 674117118) AppleWebKit/420+";
    private static final String IG_IPHONE_APP_ID = "124024574287414";
    private static final String STORIES_QUERY = "303a4ae99711322310f25250d988f3b7";

    private Social() {
    }

    // ------------------------------------------------------------------
    // Limit (429): sayt bu şəbəkədən gələn sorğuları müvəqqəti məhdudlaşdırıb.
    // Bir müddət həmin sayta sorğu göndərmirik — təkrar cəhdlər limiti uzadır.
    // ------------------------------------------------------------------
    static final long COOLDOWN_MS = 5 * 60 * 1000;
    private static final Map<String, Long> LIMITED_UNTIL = new java.util.concurrent.ConcurrentHashMap<>();

    static void checkCooldown(String platform) throws UserError {
        Long until = LIMITED_UNTIL.get(platform);
        long left = until == null ? 0 : until - System.currentTimeMillis();
        if (left > 0) {
            long minutes = Math.max(1, (left + 59999) / 60000);
            throw new UserError(name(platform) + " limiti hələ bitməyib — təxminən " + minutes
                    + " dəqiqə sonra yenidən yoxla (və ya Wi-Fi ↔ mobil internet dəyiş).");
        }
    }

    static void clearCooldowns() {
        LIMITED_UNTIL.clear();
    }

    static UserError limited(String platform, boolean loggedIn) {
        LIMITED_UNTIL.put(platform, System.currentTimeMillis() + COOLDOWN_MS);
        StringBuilder sb = new StringBuilder(name(platform))
                .append(" bu internet şəbəkəsindən gələn sorğulara müvəqqəti limit qoyub (adətən bir neçə dəqiqədən bir saata qədər).");
        if ("instagram".equals(platform) && !loggedIn) {
            sb.append("\n\n💡 «Instagram ilə daxil ol» — hesabla daxil olanda limit xeyli az olur.");
        }
        sb.append("\n\nBir az sonra və ya başqa şəbəkə ilə (Wi-Fi ↔ mobil internet) yenidən yoxla.");
        return new UserError(sb.toString());
    }

    private static String name(String platform) {
        return "tiktok".equals(platform) ? "TikTok" : "Instagram";
    }

    /** İstifadəçinin göstərdiyi xəta (izahlı, Azərbaycan dilində). */
    static final class UserError extends Exception {
        UserError(String message) {
            super(message);
        }
    }

    static final class Story {
        final String url;
        final boolean video;
        final long takenAt;

        Story(String url, boolean video, long takenAt) {
            this.url = url;
            this.video = video;
            this.takenAt = takenAt;
        }
    }

    // ------------------------------------------------------------------
    // Link / ad
    // ------------------------------------------------------------------
    /** -> {platform, username, "story"|""}; platform: instagram | tiktok. */
    static String[] parseProfile(String text, String platform) throws UserError {
        String t = text == null ? "" : text.trim();
        Matcher url = Pattern.compile("https?://\\S+").matcher(t);
        if (url.find()) {
            Uri u = Uri.parse(url.group());
            String host = u.host.toLowerCase(Locale.ROOT);
            List<String> parts = u.parts;
            if (host.contains("tiktok")) {
                for (String p : parts) {
                    if (p.startsWith("@")) return new String[]{"tiktok", p.substring(1), ""};
                }
                if (!parts.isEmpty()) return new String[]{"tiktok", parts.get(0).replace("@", ""), ""};
            }
            if (host.contains("instagram") && !parts.isEmpty()) {
                if (parts.get(0).equals("stories") && parts.size() > 1) return new String[]{"instagram", parts.get(1), "story"};
                return new String[]{"instagram", parts.get(0), ""};
            }
            throw new UserError("TikTok və ya Instagram profil linki göndər.");
        }
        String username = t.replaceFirst("^@", "").trim();
        if (!username.matches("[A-Za-z0-9._]{1,40}")) throw new UserError("İstifadəçi adını düzgün yaz (məs: @ad).");
        if (!"instagram".equals(platform) && !"tiktok".equals(platform)) throw new UserError("Platformanı seç.");
        return new String[]{platform, username, ""};
    }

    /** Sadə URL bölücü (android.net.Uri-dən asılı olmadan test etmək olsun). */
    private static final class Uri {
        final String host;
        final List<String> parts = new ArrayList<>();

        private Uri(String host) {
            this.host = host;
        }

        static Uri parse(String s) {
            String rest = s.replaceFirst("^https?://", "");
            int q = rest.indexOf('?');
            if (q >= 0) rest = rest.substring(0, q);
            String[] bits = rest.split("/");
            Uri u = new Uri(bits[0]);
            for (int i = 1; i < bits.length; i++) if (!bits[i].isEmpty()) u.parts.add(bits[i]);
            return u;
        }
    }

    // ------------------------------------------------------------------
    // TikTok
    // ------------------------------------------------------------------
    static String tiktokAvatar(String username) throws Exception {
        checkCooldown("tiktok");
        String html;
        try {
            html = new String(get("https://www.tiktok.com/@" + username, desktop()), "UTF-8");
        } catch (HttpError e) {
            if (e.code == 429 || e.code == 403) throw limited("tiktok", false);
            if (e.code == 404) throw new UserError("Bu TikTok istifadəçisi tapılmadı.");
            throw e;
        }
        Matcher m = Pattern.compile("<script id=\"__UNIVERSAL_DATA_FOR_REHYDRATION__\"[^>]*>(.*?)</script>", Pattern.DOTALL)
                .matcher(html);
        if (!m.find()) throw new UserError(
                "TikTok profili açılmadı — TikTok bu şəbəkədən yoxlama (captcha) istəyə bilər. Bir az sonra yenidən yoxla.");
        JSONObject user;
        try {
            user = new JSONObject(m.group(1)).getJSONObject("__DEFAULT_SCOPE__")
                    .getJSONObject("webapp.user-detail").getJSONObject("userInfo").getJSONObject("user");
        } catch (Exception e) {
            throw new UserError("Bu TikTok istifadəçisi tapılmadı.");
        }
        for (String key : new String[]{"avatarLarger", "avatarMedium", "avatarThumb"}) {
            String url = user.optString(key, "");
            if (!url.isEmpty()) return url;
        }
        throw new UserError("Avatar linki tapılmadı.");
    }

    // ------------------------------------------------------------------
    // Instagram
    // ------------------------------------------------------------------
    /** web_profile_info -> user JSON. cookies — Instagram-a daxil olunubsa (yoxdursa null). */
    static JSONObject instagramUser(String username, String cookies) throws Exception {
        checkCooldown("instagram");
        Map<String, String> h = desktop();
        h.put("X-IG-App-ID", IG_WEB_APP_ID);
        h.put("Referer", "https://www.instagram.com/");
        if (cookies != null) h.put("Cookie", cookies);
        byte[] body;
        try {
            body = get("https://www.instagram.com/api/v1/users/web_profile_info/?username="
                    + URLEncoder.encode(username, "UTF-8"), h);
        } catch (HttpError e) {
            if (e.code == 404) throw new UserError("@" + username + " adlı Instagram hesabı tapılmadı.");
            if (e.code == 429) throw limited("instagram", cookies != null);
            if (e.code == 401 || e.code == 302 || e.code == 403) throw new UserError(cookies == null
                    ? "Instagram hesabsız sorğunu qəbul etmədi. «Instagram ilə daxil ol» et və yenidən yoxla."
                    : "Instagram sessiyasının vaxtı bitib — yenidən «Instagram ilə daxil ol».");
            throw e;
        }
        JSONObject user = new JSONObject(new String(body, "UTF-8")).optJSONObject("data");
        user = user == null ? null : user.optJSONObject("user");
        if (user == null) throw new UserError("@" + username + " adlı Instagram hesabı tapılmadı.");
        return user;
    }

    /** Daxil olunubsa 1080×1080 profil şəkli (i.instagram.com mobil API), yoxdursa null. */
    static String instagramHdPicture(String userId, String cookies) {
        if (cookies == null) return null;
        try {
            byte[] body = get("https://i.instagram.com/api/v1/users/" + userId + "/info/", iphone(cookies));
            JSONObject user = new JSONObject(new String(body, "UTF-8")).optJSONObject("user");
            JSONObject hd = user == null ? null : user.optJSONObject("hd_profile_pic_url_info");
            String url = hd == null ? "" : hd.optString("url", "");
            return url.isEmpty() ? null : url;
        } catch (Exception e) {
            return null;  // HD alınmadı — adi keyfiyyət qalır
        }
    }

    /** Story-lər (köhnədən yeniyə). Hesab sahibi baxanı görmür. */
    static List<Story> instagramStories(String userId, String cookies) throws Exception {
        Map<String, String> h = desktop();
        h.put("X-IG-App-ID", IG_WEB_APP_ID);
        h.put("Referer", "https://www.instagram.com/");
        h.put("Cookie", cookies);
        String variables = "{\"reel_ids\":[\"" + userId + "\"],\"precomposed_overlay\":false}";
        byte[] body;
        try {
            body = get("https://www.instagram.com/graphql/query/?query_hash=" + STORIES_QUERY + "&variables="
                    + URLEncoder.encode(variables, "UTF-8"), h);
        } catch (HttpError e) {
            if (e.code == 429) throw limited("instagram", true);
            if (e.code == 401 || e.code == 302 || e.code == 403) throw new UserError(
                    "Instagram sessiyasının vaxtı bitib — menyudan yenidən «Instagram ilə daxil ol».");
            throw e;
        }
        JSONArray reels = new JSONObject(new String(body, "UTF-8")).getJSONObject("data").optJSONArray("reels_media");
        List<Story> out = new ArrayList<>();
        if (reels == null) return out;
        for (int r = 0; r < reels.length(); r++) {
            JSONArray items = reels.getJSONObject(r).optJSONArray("items");
            if (items == null) continue;
            for (int i = 0; i < items.length(); i++) {
                JSONObject it = items.getJSONObject(i);
                boolean video = it.optBoolean("is_video");
                JSONArray res = it.optJSONArray(video ? "video_resources" : "display_resources");
                String url = res != null && res.length() > 0 ? res.getJSONObject(res.length() - 1).optString("src") : "";
                if (url.isEmpty()) url = it.optString(video ? "video_url" : "display_url", "");
                if (!url.isEmpty()) out.add(new Story(url, video, it.optLong("taken_at_timestamp")));
            }
        }
        out.sort((a, b) -> Long.compare(a.takenAt, b.takenAt));
        return out;
    }

    /** Mobil API başlıqları; sessiyadan Bearer token qurulur (instaloader kimi). */
    private static Map<String, String> iphone(String cookies) {
        Map<String, String> h = new HashMap<>();
        h.put("User-Agent", IG_IPHONE_UA);
        h.put("x-ig-app-id", IG_IPHONE_APP_ID);
        h.put("x-ig-capabilities", "36r/F/8=");
        h.put("x-ig-connection-type", "WiFi");
        h.put("x-ig-app-locale", "en-US");
        h.put("x-pigeon-session-id", UUID.randomUUID().toString());
        h.put("x-pigeon-rawclienttime", String.format(Locale.ROOT, "%.6f", System.currentTimeMillis() / 1000.0));
        String sessionId = cookie(cookies, "sessionid");
        String userId = cookie(cookies, "ds_user_id");
        if (sessionId != null && userId != null) {
            String json = "{\"ds_user_id\":\"" + userId + "\",\"sessionid\":\"" + sessionId + "\"}";
            h.put("authorization", "Bearer IGT:2:" + Base64.encodeToString(json.getBytes(), Base64.NO_WRAP));
            h.put("ig-intended-user-id", userId);
        } else {
            h.put("Cookie", cookies);
        }
        return h;
    }

    static String cookie(String cookies, String name) {
        if (cookies == null) return null;
        for (String part : cookies.split(";")) {
            String p = part.trim();
            if (p.startsWith(name + "=")) return p.substring(name.length() + 1);
        }
        return null;
    }

    // ------------------------------------------------------------------
    // HTTP
    // ------------------------------------------------------------------
    static final class HttpError extends IOException {
        final int code;

        HttpError(int code) {
            super("HTTP " + code);
            this.code = code;
        }
    }

    static Map<String, String> desktop() {
        Map<String, String> h = new HashMap<>();
        h.put("User-Agent", DESKTOP_UA);
        h.put("Accept-Language", "en-US,en;q=0.9");
        return h;
    }

    static byte[] get(String url, Map<String, String> headers) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(20000);
        c.setReadTimeout(60000);
        c.setInstanceFollowRedirects(false);
        for (Map.Entry<String, String> e : headers.entrySet()) c.setRequestProperty(e.getKey(), e.getValue());
        int code = c.getResponseCode();
        if (code >= 300 && code < 400) {
            String location = c.getHeaderField("Location");
            c.disconnect();
            // Instagram girişə yönləndirir — bu, "icazə yoxdur" deməkdir
            if (location == null || location.contains("/accounts/login")) throw new HttpError(302);
            return get(new URL(new URL(url), location).toString(), headers);
        }
        if (code != 200) {
            c.disconnect();
            throw new HttpError(code);
        }
        try (InputStream in = c.getInputStream()) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            return out.toByteArray();
        } finally {
            c.disconnect();
        }
    }
}
