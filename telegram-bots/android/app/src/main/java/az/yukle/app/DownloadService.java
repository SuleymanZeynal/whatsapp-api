package az.yukle.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;

/**
 * Yükləmə zamanı tətbiq arxa plana keçəndə (məs: YouTube-a qayıdanda) Android onu dayandırmasın:
 * ön plan xidməti + bildirişdə irəliləyiş.
 */
public class DownloadService extends Service implements Jobs.Listener {
    private static final String CHANNEL = "downloads";
    private static final int ID = 1;

    @Override
    public void onCreate() {
        super.onCreate();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, "Yükləmələr", NotificationManager.IMPORTANCE_LOW);
            getSystemService(NotificationManager.class).createNotificationChannel(ch);
        }
        Jobs.addListener(this);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        Notification n = build(Jobs.current());
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(ID, n);
        }
        Jobs.Job job = Jobs.current();
        if (job == null || !job.running) stopSelf();
        return START_NOT_STICKY;
    }

    @Override
    public void onJob(Jobs.Job job) {
        if (job.running) {
            getSystemService(NotificationManager.class).notify(ID, build(job));
            return;
        }
        stopForeground(true);
        stopSelf();
        // Bitdi — tətbiq bağlıdırsa, istifadəçi bildirişdən görsün
        NotificationManager nm = getSystemService(NotificationManager.class);
        String text = job.error != null ? "❌ " + job.error : job.note != null ? job.note : "✅ Hazırdır";
        nm.notify(2, base().setContentTitle(job.error != null ? "Alınmadı" : "Yükləndi").setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text)).setAutoCancel(true).setOngoing(false).build());
    }

    @Override
    public void onDestroy() {
        Jobs.removeListener(this);
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private Notification build(Jobs.Job job) {
        Notification.Builder b = base().setOngoing(true).setContentTitle("Yüklənir…")
                .setContentText(job == null ? "Hazırlanır…" : job.message);
        if (job != null && job.progress >= 0) b.setProgress(100, (int) job.progress, false);
        else b.setProgress(0, 0, true);
        return b.build();
    }

    @SuppressWarnings("deprecation")
    private Notification.Builder base() {
        Notification.Builder b = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(this, CHANNEL) : new Notification.Builder(this);
        Intent open = new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pi = PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE);
        return b.setSmallIcon(android.R.drawable.stat_sys_download).setContentIntent(pi).setOnlyAlertOnce(true);
    }
}
