package az.yukle.app;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * Hazır faylı telefonun ümumi qovluğuna saxlayır — qalereyada / musiqi pleyerində görünsün:
 * video → Movies/Yüklə, mahnı → Music/Yüklə, şəkil → Pictures/Yüklə.
 */
final class Saver {
    static final String FOLDER = "Yüklə";

    private Saver() {
    }

    static String mimeFor(String name) {
        String n = name.toLowerCase(java.util.Locale.ROOT);
        if (n.endsWith(".mp4") || n.endsWith(".m4v")) return "video/mp4";
        if (n.endsWith(".webm")) return "video/webm";
        if (n.endsWith(".mkv")) return "video/x-matroska";
        if (n.endsWith(".mov")) return "video/quicktime";
        if (n.endsWith(".mp3")) return "audio/mpeg";
        if (n.endsWith(".m4a")) return "audio/mp4";
        if (n.endsWith(".opus") || n.endsWith(".ogg")) return "audio/ogg";
        if (n.endsWith(".png")) return "image/png";
        if (n.endsWith(".webp")) return "image/webp";
        if (n.endsWith(".jpg") || n.endsWith(".jpeg")) return "image/jpeg";
        return "application/octet-stream";
    }

    static String kindFor(String mime) {
        if (mime.startsWith("video/")) return "video";
        if (mime.startsWith("audio/")) return "audio";
        if (mime.startsWith("image/")) return "image";
        return "file";
    }

    /** Android 9 və köhnə: yaddaşa yazmaq üçün icazə lazımdır. */
    static boolean needsStoragePermission() {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.Q;
    }

    static Uri save(Context ctx, File src, String name, String mime) throws IOException {
        String kind = kindFor(mime);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            Uri collection;
            String dir;
            switch (kind) {
                case "video":
                    collection = MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
                    dir = Environment.DIRECTORY_MOVIES;
                    break;
                case "audio":
                    collection = MediaStore.Audio.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
                    dir = Environment.DIRECTORY_MUSIC;
                    break;
                case "image":
                    collection = MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
                    dir = Environment.DIRECTORY_PICTURES;
                    break;
                default:
                    collection = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
                    dir = Environment.DIRECTORY_DOWNLOADS;
            }
            ContentResolver resolver = ctx.getContentResolver();
            ContentValues v = new ContentValues();
            v.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
            v.put(MediaStore.MediaColumns.MIME_TYPE, mime);
            v.put(MediaStore.MediaColumns.RELATIVE_PATH, dir + "/" + FOLDER);
            v.put(MediaStore.MediaColumns.IS_PENDING, 1);
            Uri uri = resolver.insert(collection, v);
            if (uri == null) throw new IOException("Faylı saxlamaq olmadı.");
            try (InputStream in = new FileInputStream(src); OutputStream out = resolver.openOutputStream(uri)) {
                copy(in, out);
            } catch (IOException e) {
                resolver.delete(uri, null, null);
                throw e;
            }
            v.clear();
            v.put(MediaStore.MediaColumns.IS_PENDING, 0);
            resolver.update(uri, v, null, null);
            return uri;
        }
        // Android 7–9: ümumi qovluğa yaz, sonra media skaneri content:// ünvanı verir
        String dir = "video".equals(kind) ? Environment.DIRECTORY_MOVIES : "audio".equals(kind)
                ? Environment.DIRECTORY_MUSIC : "image".equals(kind) ? Environment.DIRECTORY_PICTURES
                : Environment.DIRECTORY_DOWNLOADS;
        File folder = new File(Environment.getExternalStoragePublicDirectory(dir), FOLDER);
        if (!folder.isDirectory() && !folder.mkdirs()) throw new IOException("Qovluq yaradılmadı: " + folder);
        File dst = unique(folder, name);
        try (InputStream in = new FileInputStream(src); OutputStream out = new FileOutputStream(dst)) {
            copy(in, out);
        }
        final Uri[] found = new Uri[1];
        CountDownLatch latch = new CountDownLatch(1);
        MediaScannerConnection.scanFile(ctx, new String[]{dst.getAbsolutePath()}, new String[]{mime}, (path, uri) -> {
            found[0] = uri;
            latch.countDown();
        });
        try {
            latch.await(15, TimeUnit.SECONDS);
        } catch (InterruptedException ignored) {
        }
        if (found[0] == null) throw new IOException("Fayl saxlandı, amma qalereyaya əlavə olunmadı: " + dst);
        return found[0];
    }

    private static File unique(File folder, String name) {
        File f = new File(folder, name);
        int dot = name.lastIndexOf('.');
        String base = dot > 0 ? name.substring(0, dot) : name;
        String ext = dot > 0 ? name.substring(dot) : "";
        for (int i = 2; f.exists(); i++) f = new File(folder, base + " (" + i + ")" + ext);
        return f;
    }

    private static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] buf = new byte[65536];
        int n;
        while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
    }
}
