package az.yukle.app;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;

import com.yausername.ffmpeg.FFmpeg;
import com.yausername.youtubedl_android.YoutubeDL;
import com.yausername.youtubedl_android.YoutubeDLRequest;
import com.yausername.youtubedl_android.YoutubeDLResponse;

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import kotlin.Unit;

/**
 * Yükləmə işləri — hamısı telefonun özündə: yt-dlp + ffmpeg (video, MP3), TikTok/Instagram (avatar, story).
 * Eyni anda bir iş; irəliləyiş ekranda və bildirişdə görünür.
 */
final class Jobs {
    static final int MAX_PLAYLIST = 30;
    private static final long UPDATE_EVERY_MS = 2L * 24 * 3600 * 1000;  // yt-dlp 2 gündən bir yenilənir

    static final class Result {
        final String name, mime, kind, title;
        final Uri uri;
        final long size;

        Result(String name, String mime, String title, Uri uri, long size) {
            this.name = name;
            this.mime = mime;
            this.kind = Saver.kindFor(mime);
            this.title = title;
            this.uri = uri;
            this.size = size;
        }
    }

    static final class Job {
        final String kind, input;
        volatile boolean running = true;
        volatile String message = "Hazırlanır…", error, note;
        volatile float progress = -1;
        final List<Result> results = new CopyOnWriteArrayList<>();

        Job(String kind, String input) {
            this.kind = kind;
            this.input = input;
        }
    }

    interface Listener {
        void onJob(Job job);
    }

    private static final List<Listener> LISTENERS = new CopyOnWriteArrayList<>();
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static volatile Job current;
    private static volatile boolean ready;

    private Jobs() {
    }

    static Job current() {
        return current;
    }

    static void addListener(Listener l) {
        LISTENERS.add(l);
    }

    static void removeListener(Listener l) {
        LISTENERS.remove(l);
    }

    private static void changed(Job job) {
        MAIN.post(() -> {
            for (Listener l : LISTENERS) l.onJob(job);
        });
    }

    // ------------------------------------------------------------------
    // Başlatmaq
    // ------------------------------------------------------------------
    /**
     * kind: video | music | avatar. igCookies — Instagram-a daxil olunubsa (əsas axında alınır).
     * Səhv giriş üçün Social.UserError atır.
     */
    static Job start(Context ctx, String kind, String input, String platform, boolean story, String igCookies)
            throws Social.UserError {
        Job running = current;
        if (running != null && running.running) throw new Social.UserError("Əvvəlki yükləmə hələ bitməyib — bir az gözlə.");
        String text = input == null ? "" : input.trim();
        Runnable work;
        Context app = ctx.getApplicationContext();
        Job job;
        if ("video".equals(kind) || "music".equals(kind)) {
            String url = link(text);
            if (url == null) throw new Social.UserError("Linki yapışdır (məs: https://youtu.be/...).");
            job = new Job(kind, url);
            work = () -> ytdlp(app, job, url, "music".equals(kind), igCookies);
        } else if ("avatar".equals(kind)) {
            String[] p = Social.parseProfile(text, platform);
            boolean stories = story || "story".equals(p[2]);
            if (stories && !"instagram".equals(p[0])) throw new Social.UserError("Story-lər yalnız Instagram üçündür.");
            if (stories && igCookies == null) throw new Social.UserError(
                    "Story-lərə baxmaq üçün menyudan (⋮) «Instagram ilə daxil ol».");
            job = new Job(stories ? "story" : "avatar", "@" + p[1]);
            work = stories ? () -> story(app, job, p[1], igCookies) : () -> avatar(app, job, p[0], p[1], igCookies);
        } else {
            throw new Social.UserError("Naməlum əməliyyat.");
        }
        current = job;
        changed(job);
        Intent service = new Intent(app, DownloadService.class);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) app.startForegroundService(service);
        else app.startService(service);
        new Thread(() -> {
            try {
                work.run();
                if (job.results.isEmpty() && job.error == null) job.error = "Heç nə yüklənmədi.";
            } catch (Throwable t) {
                job.error = userMessage(t);
            } finally {
                job.running = false;
                job.progress = -1;
                changed(job);
            }
        }, "yukle-job").start();
        return job;
    }

    static String link(String text) {
        Matcher m = Pattern.compile("https?://\\S+").matcher(text == null ? "" : text);
        return m.find() ? m.group() : null;
    }

    // ------------------------------------------------------------------
    // yt-dlp (video / MP3)
    // ------------------------------------------------------------------
    static synchronized void init(Context ctx) throws Exception {
        if (ready) return;
        YoutubeDL.getInstance().init(ctx);   // Python və yt-dlp ilk dəfə açılır (bir neçə saniyə)
        FFmpeg.getInstance().init(ctx);
        ready = true;
    }

    /** yt-dlp saytlarla ayaqlaşmaq üçün tez-tez yenilənir — 2 gündən bir, fonda. */
    static void maybeUpdate(Context ctx, boolean force) {
        Context app = ctx.getApplicationContext();
        SharedPreferences prefs = app.getSharedPreferences("yukle", Context.MODE_PRIVATE);
        if (!force && System.currentTimeMillis() - prefs.getLong("ytdlp_updated", 0) < UPDATE_EVERY_MS) return;
        new Thread(() -> {
            try {
                init(app);
                YoutubeDL.getInstance().updateYoutubeDL(app, YoutubeDL.UpdateChannel._STABLE);
                prefs.edit().putLong("ytdlp_updated", System.currentTimeMillis()).apply();
            } catch (Throwable ignored) {
                // internet yoxdur və s. — növbəti açılışda yenə cəhd olunacaq
            }
        }, "yukle-update").start();
    }

    static String ytdlpVersion(Context ctx) {
        try {
            init(ctx.getApplicationContext());
            return YoutubeDL.getInstance().versionName(ctx.getApplicationContext());
        } catch (Throwable t) {
            return "?";
        }
    }

    private static void ytdlp(Context ctx, Job job, String url, boolean audio, String igCookies) {
        job.message = "Hazırlanır…";
        changed(job);
        File dir = new File(ctx.getCacheDir(), "job_" + System.currentTimeMillis());
        try {
            init(ctx);
            if (!dir.mkdirs()) throw new IOException("Müvəqqəti qovluq yaradılmadı.");
            YoutubeDLRequest req = new YoutubeDLRequest(url);
            req.addOption("-o", dir.getAbsolutePath() + "/%(title).70B.%(ext)s");
            req.addOption("--no-mtime");
            req.addOption("--newline");
            if (audio) {
                req.addOption("-f", "bestaudio/best");
                req.addOption("-x");
                req.addOption("--audio-format", "mp3");
                req.addOption("--audio-quality", "192K");
                req.addOption("--embed-metadata");
                req.addOption("--yes-playlist");
                req.addOption("--playlist-end", MAX_PLAYLIST);
                req.addOption("--ignore-errors");  // pleylistdə biri alınmasa, qalanları davam etsin
            } else {
                String host = url.toLowerCase(Locale.ROOT);
                if (host.contains("tiktok.com")) {  // logosuz (watermark-siz)
                    req.addOption("-f", "best[format_note!*=watermark][ext=mp4]/best[format_note!*=watermark]/best[ext=mp4]/best");
                } else {
                    req.addOption("-f", "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b");
                    req.addOption("-S", "res:1080,vcodec:h264,acodec:aac,ext:mp4:m4a");
                    req.addOption("--merge-output-format", "mp4");
                }
                req.addOption("--no-playlist");
            }
            if (igCookies != null && url.contains("instagram.com")) {
                req.addOption("--cookies", cookieFile(ctx, igCookies).getAbsolutePath());
            }
            Pattern item = Pattern.compile("Downloading item (\\d+) of (\\d+)");
            final String[] position = {""};
            YoutubeDLResponse response = null;
            Exception failure = null;
            try {
                response = YoutubeDL.getInstance().execute(req, null, (progress, eta, line) -> {
                    Matcher m = item.matcher(line == null ? "" : line);
                    if (m.find()) position[0] = m.group(1) + "/" + m.group(2) + " · ";
                    if (progress != null && progress >= 0) {
                        job.progress = progress;
                        job.message = position[0] + String.format(Locale.ROOT, "%.0f%%", progress)
                                + (eta != null && eta > 0 ? " · " + eta + " san qalıb" : "");
                    } else if (line != null && line.contains("[ExtractAudio]")) {
                        job.message = position[0] + "MP3-ə çevrilir…";
                    } else if (line != null && line.contains("[Merger]")) {
                        job.message = "Video və səs birləşdirilir…";
                    }
                    changed(job);
                    return Unit.INSTANCE;
                });
            } catch (Exception e) {
                failure = e;  // pleylistdə bir neçə mahnı alınmayanda da xəta qaytarır — faylları yenə yoxla
            }
            job.message = "Telefona saxlanılır…";
            job.progress = -1;
            changed(job);
            File[] files = dir.listFiles((d, name) -> !name.endsWith(".part") && !name.endsWith(".ytdl")
                    && !name.endsWith(".json") && !name.contains(".temp.") && !name.endsWith(".webp"));
            if (files == null || files.length == 0) {
                if (failure != null) throw failure;
                throw new Social.UserError("Heç nə yüklənmədi.");
            }
            Arrays.sort(files, (a, b) -> Long.compare(a.lastModified(), b.lastModified()));
            for (File f : files) {
                String mime = Saver.mimeFor(f.getName());
                Uri uri = Saver.save(ctx, f, f.getName(), mime);
                String title = f.getName().replaceFirst("\\.[^.]+$", "");
                job.results.add(new Result(f.getName(), mime, title, uri, f.length()));
                changed(job);
            }
            if (failure != null && audio) job.note = "⚠️ Bəzi mahnılar yüklənmədi.";
            else if (audio && job.results.size() > 1) job.note = "✅ " + job.results.size() + " mahnı → Musiqi/Yüklə";
            else job.note = audio ? "✅ Musiqi/Yüklə qovluğuna saxlanıldı" : "✅ Qalereyada: Movies/Yüklə";
        } catch (RuntimeException e) {
            throw e;
        } catch (Exception e) {
            throw new RuntimeException(e);
        } finally {
            deleteTree(dir);
        }
    }

    private static File cookieFile(Context ctx, String cookies) throws IOException {
        File f = new File(ctx.getCacheDir(), "ig_cookies.txt");
        StringBuilder sb = new StringBuilder("# Netscape HTTP Cookie File\n");
        long expiry = System.currentTimeMillis() / 1000 + 30L * 24 * 3600;
        for (String part : cookies.split(";")) {
            String p = part.trim();
            int eq = p.indexOf('=');
            if (eq <= 0) continue;
            sb.append(".instagram.com\tTRUE\t/\tTRUE\t").append(expiry).append('\t')
                    .append(p, 0, eq).append('\t').append(p.substring(eq + 1)).append('\n');
        }
        try (FileOutputStream out = new FileOutputStream(f)) {
            out.write(sb.toString().getBytes("UTF-8"));
        }
        return f;
    }

    // ------------------------------------------------------------------
    // Avatar / story
    // ------------------------------------------------------------------
    private static void avatar(Context ctx, Job job, String platform, String username, String igCookies) {
        try {
            job.message = "Profil şəkli axtarılır…";
            changed(job);
            String url, quality;
            if ("tiktok".equals(platform)) {
                url = Social.tiktokAvatar(username);
                quality = "HD";
            } else {
                JSONObject user = Social.instagramUser(username, igCookies);
                String hd = Social.instagramHdPicture(user.optString("id"), igCookies);
                if (hd != null) {
                    url = hd;
                    quality = "Full HD 1080×1080";
                } else {
                    url = user.optString("profile_pic_url_hd", user.optString("profile_pic_url"));
                    quality = igCookies == null ? "adi keyfiyyət (Full HD üçün menyudan «Instagram ilə daxil ol»)"
                            : "adi keyfiyyət";
                }
            }
            byte[] data = Social.get(url, Social.desktop());
            saveBytes(ctx, job, data, username + "_" + platform + "_hd.jpg", "@" + username);
            job.note = "✅ @" + username + " · " + quality;
        } catch (RuntimeException e) {
            throw e;
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }

    private static void story(Context ctx, Job job, String username, String igCookies) {
        try {
            job.message = "Story-lər yoxlanılır…";
            changed(job);
            JSONObject user = Social.instagramUser(username, igCookies);
            if (user.optBoolean("is_private") && !user.optBoolean("followed_by_viewer")) {
                throw new Social.UserError("@" + username + " gizli hesabdır — story-lərinə baxmaq olmur.");
            }
            List<Social.Story> items = Social.instagramStories(user.optString("id"), igCookies);
            if (items.isEmpty()) throw new Social.UserError("@" + username + " son 24 saatda story paylaşmayıb.");
            int i = 0;
            for (Social.Story s : items) {
                i++;
                job.message = "Story yüklənir: " + i + "/" + items.size();
                job.progress = 100f * (i - 1) / items.size();
                changed(job);
                saveBytes(ctx, job, Social.get(s.url, Social.desktop()),
                        username + "_story_" + i + (s.video ? ".mp4" : ".jpg"), "Story " + i);
            }
            job.note = "✅ @" + username + " · " + job.results.size() + " story · 🕶 anonim";
        } catch (RuntimeException e) {
            throw e;
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }

    private static void saveBytes(Context ctx, Job job, byte[] data, String name, String title) throws IOException {
        File tmp = new File(ctx.getCacheDir(), "dl_" + System.nanoTime());
        try (FileOutputStream out = new FileOutputStream(tmp)) {
            out.write(data);
        }
        try {
            String mime = Saver.mimeFor(name);
            job.results.add(new Result(name, mime, title, Saver.save(ctx, tmp, name, mime), data.length));
            changed(job);
        } finally {
            //noinspection ResultOfMethodCallIgnored
            tmp.delete();
        }
    }

    // ------------------------------------------------------------------
    // Xətalar
    // ------------------------------------------------------------------
    static String userMessage(Throwable t) {
        Throwable e = t;
        while (e instanceof RuntimeException && e.getCause() != null && !(e instanceof Social.UserError)) e = e.getCause();
        if (e instanceof Social.UserError) return e.getMessage();
        String text = String.valueOf(e.getMessage()).toLowerCase(Locale.ROOT);
        if (e instanceof java.net.UnknownHostException || text.contains("unable to resolve host")
                || text.contains("failed to resolve") || text.contains("network is unreachable")) {
            return "İnternet yoxdur — bağlantını yoxla.";
        }
        if (text.contains("unsupported url")) return "Bu link dəstəklənmir.";
        if (text.contains("private") || text.contains("login") || text.contains("sign in")) {
            return "Bu məzmun gizlidir və ya giriş tələb edir.";
        }
        if (text.contains("429") || text.contains("too many requests")) return "Sayt çox sorğu səbəbindən blokladı. Bir az sonra yenidən cəhd et.";
        if (text.contains("not found") || text.contains("404") || text.contains("unavailable")) {
            return "Tapılmadı — link silinib və ya səhvdir.";
        }
        if (text.contains("no space")) return "Telefonda yer qalmayıb.";
        return "Yükləmək alınmadı. Linki yoxla; alınmasa menyudan «Yükləyicini yenilə» et.";
    }

    private static void deleteTree(File f) {
        if (f == null || !f.exists()) return;
        File[] children = f.listFiles();
        if (children != null) for (File c : children) deleteTree(c);
        //noinspection ResultOfMethodCallIgnored
        f.delete();
    }

    static String sizeText(long bytes) {
        if (bytes >= 1024 * 1024) return String.format(Locale.ROOT, "%.1f MB", bytes / 1048576.0);
        return Math.max(1, bytes / 1024) + " KB";
    }

    static List<Result> snapshot(Job job) {
        return new ArrayList<>(job.results);
    }
}
