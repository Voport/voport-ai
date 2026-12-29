package com.voport.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.ComponentName;
import android.content.Context;
import android.content.ContentUris;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Insets;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.provider.Settings;
import android.util.Base64;
import android.util.Size;
import android.view.HapticFeedbackConstants;
import android.view.MotionEvent;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Enumeration;
import java.util.LinkedHashSet;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

public class MainActivity extends Activity {
    private static final int REQ_RECORD_AUDIO = 1001;
    private static final int REQ_CAMERA = 1002;
    private static final int REQ_MEDIA_IMAGES = 1003;
    private static final int REQ_POST_NOTIFICATIONS = 1004;
    private static final String CHANNEL_TASK_START = "voport_task_start";
    private static final String CHANNEL_TASK_FINISH = "voport_task_finish";
    private static final String CHANNEL_UNREAD_BADGE = "voport_unread_badge";
    private static final int NOTIF_ID_UNREAD_BADGE = 99001;
    private static final String EXTRA_OPEN_TAB = "voport_open_tab";
    private static final int REQ_QR_SCAN = 2001;
    private static final int REQ_FILE_CHOOSER = 2002;
    private static final int REQ_NATIVE_PICK_FILE = 2003;
    private static final int SAMPLE_RATE = 16000;
    private static final int MAX_RECORD_MS = 180_000;
    private static final String ALIAS_CERULEAN = "com.voport.app.MainActivityDefault";
    private static final String ALIAS_BLACKGOLD = "com.voport.app.MainActivityBlackGold";
    private static final String ALIAS_PIXEL = "com.voport.app.MainActivityPixel";

    private WebView webView;
    private SharedPreferences prefs;
    private DeskSoundEngine soundEngine;
    private final ExecutorService executor = Executors.newCachedThreadPool();

    private volatile float lastInsetTopDp = 32f;
    private volatile float lastInsetNavBottomDp = 18f;
    private volatile float lastInsetImeBottomDp = 0f;
    private volatile boolean pageLoaded = false;
    private volatile String currentMainFrameUrl = "file:///android_asset/www/index.html";
    private volatile boolean pendingQrScan = false;
    private volatile String pendingOpenTab = "";
    private volatile boolean deskModeEnabled = false;
    private volatile String deskOrientationMode = "auto";
    private PowerManager.WakeLock deskWakeLock;

    private final AtomicBoolean isRecording = new AtomicBoolean(false);
    private volatile Thread recordThread;
    private volatile ByteArrayOutputStream pcmStream;
    private ValueCallback<Uri[]> filePathCallback;
    private volatile String pendingUploadBaseUrl = "";
    private volatile String pendingUploadToken = "";

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("voport_prefs", MODE_PRIVATE);
        soundEngine = new DeskSoundEngine(getApplicationContext());
        createNotificationChannels();

        Window win = getWindow();
        win.setStatusBarColor(Color.TRANSPARENT);
        win.setNavigationBarColor(Color.TRANSPARENT);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            win.setDecorFitsSystemWindows(false);
        }

        webView = new WebView(this);
        webView.setBackgroundColor(isSystemDarkMode() ? Color.parseColor("#0C1014") : Color.parseColor("#F3F4F0"));
        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowFileAccessFromFileURLs(false);
        settings.setAllowUniversalAccessFromFileURLs(false);
        applyFontScale(getResources().getConfiguration());
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);

        webView.addJavascriptInterface(new NativeBridge(), "NativeBridge");
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(
                WebView view,
                ValueCallback<Uri[]> callback,
                FileChooserParams params
            ) {
                if (filePathCallback != null) {
                    try { filePathCallback.onReceiveValue(null); } catch (Exception ignored) {}
                }
                filePathCallback = callback;
                try {
                    Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                    intent.addCategory(Intent.CATEGORY_OPENABLE);
                    intent.setType("*/*");
                    intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, false);
                    startActivityForResult(Intent.createChooser(intent, "选择附件或图片"), REQ_FILE_CHOOSER);
                    return true;
                } catch (Exception e) {
                    filePathCallback = null;
                    return false;
                }
            }
        });
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request != null ? request.getUrl() : null;
                if (uri == null) return true;
                String url = uri.toString();
                if (url.startsWith("file:///android_asset/www/")) {
                    return false;
                }
                String scheme = uri.getScheme() != null ? uri.getScheme().toLowerCase() : "";
                if ("http".equals(scheme) || "https".equals(scheme)) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, uri));
                    } catch (Throwable ignored) {}
                }
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                currentMainFrameUrl = url != null ? url : "";
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                currentMainFrameUrl = url != null ? url : currentMainFrameUrl;
                pageLoaded = true;
                pushInsetsToJs();
                applySystemBarAppearance(isSystemDarkMode());
                flushPendingOpenTab();
            }
        });

        webView.setOnApplyWindowInsetsListener((v, insets) -> {
            float density = getResources().getDisplayMetrics().density;
            if (density <= 0f) density = 1f;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                Insets top = insets.getInsets(WindowInsets.Type.statusBars() | WindowInsets.Type.displayCutout());
                Insets nav = insets.getInsets(WindowInsets.Type.navigationBars());
                Insets ime = insets.getInsets(WindowInsets.Type.ime());
                lastInsetTopDp = top.top / density;
                lastInsetNavBottomDp = nav.bottom / density;
                lastInsetImeBottomDp = ime.bottom / density;
            } else {
                lastInsetTopDp = insets.getSystemWindowInsetTop() / density;
                int sysBottom = insets.getSystemWindowInsetBottom();
                float sysBottomDp = sysBottom / density;
                if (sysBottomDp > 100f) {
                    lastInsetImeBottomDp = sysBottomDp;
                } else {
                    lastInsetNavBottomDp = sysBottomDp;
                    lastInsetImeBottomDp = 0f;
                }
            }
            pushInsetsToJs();
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                return WindowInsets.CONSUMED;
            }
            return insets;
        });

        setContentView(webView);
        applySystemBarAppearance(isSystemDarkMode());
        webView.loadUrl("file:///android_asset/www/index.html");
        handleOpenIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleOpenIntent(intent);
    }

    /* ==================== TASK STATUS NOTIFICATIONS ==================== */
    // Two separate channels so Android's own notification settings can mute
    // "task started" independently from "task finished".
    private void createNotificationChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        try {
            NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm == null) return;
            NotificationChannel start = new NotificationChannel(
                CHANNEL_TASK_START, "任务开始", NotificationManager.IMPORTANCE_DEFAULT);
            start.setDescription("Agent 开始处理任务时推送一条通知");
            // The app already plays its own status cue; keep system notifications silent.
            start.setSound(null, null);
            start.enableVibration(false);
            start.setShowBadge(false);
            NotificationChannel finish = new NotificationChannel(
                CHANNEL_TASK_FINISH, "任务结束", NotificationManager.IMPORTANCE_DEFAULT);
            finish.setDescription("Agent 完成或中断任务时推送一条通知");
            finish.setSound(null, null);
            finish.enableVibration(false);
            finish.setShowBadge(true);
            NotificationChannel badge = new NotificationChannel(
                CHANNEL_UNREAD_BADGE, "未读回复角标", NotificationManager.IMPORTANCE_LOW);
            badge.setDescription("在桌面应用图标上显示未读完成回复数量红点");
            badge.setSound(null, null);
            badge.enableVibration(false);
            badge.setShowBadge(true);
            nm.createNotificationChannel(start);
            nm.createNotificationChannel(finish);
            nm.createNotificationChannel(badge);
        } catch (Exception ignored) {}
    }

    private boolean notificationsAllowed() {
        if (Build.VERSION.SDK_INT >= 33) {
            return checkSelfPermission("android.permission.POST_NOTIFICATIONS") == PackageManager.PERMISSION_GRANTED;
        }
        try {
            NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            return nm == null || nm.areNotificationsEnabled();
        } catch (Exception ignored) {
            return false;
        }
    }

    private String resolveActiveLauncherClassName() {
        String choice = resolveActiveAppIconChoice();
        if ("blackgold".equals(choice)) return ALIAS_BLACKGOLD;
        if ("pixel".equals(choice)) return ALIAS_PIXEL;
        return ALIAS_CERULEAN;
    }

    private void applyAppUnreadBadge(int rawCount) {
        final int count = Math.max(0, Math.min(999, rawCount));
        // 1. Huawei / Honor EMUI & HarmonyOS launcher exact numeric badge (Mate 40 Pro, etc.)
        try {
            Bundle extra = new Bundle();
            extra.putString("package", getPackageName());
            extra.putString("class", resolveActiveLauncherClassName());
            extra.putInt("badgenumber", count);
            getContentResolver().call(
                Uri.parse("content://com.huawei.android.launcher.settings/badge/"),
                "change_badge",
                null,
                extra
            );
        } catch (Exception ignored) {}

        // 2. Standard Android 8+ launcher badge (Pixel Launcher, OneUI, HyperOS, etc.)
        try {
            NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm == null) return;
            if (count <= 0) {
                nm.cancel(NOTIF_ID_UNREAD_BADGE);
                return;
            }
            if (!notificationsAllowed()) return;
            Intent it = new Intent(MainActivity.this, MainActivity.class);
            it.putExtra(EXTRA_OPEN_TAB, "activity");
            it.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            int piFlags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= 23) piFlags |= PendingIntent.FLAG_IMMUTABLE;
            PendingIntent pi = PendingIntent.getActivity(MainActivity.this, 1, it, piFlags);
            Notification.Builder b = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(MainActivity.this, CHANNEL_UNREAD_BADGE)
                : new Notification.Builder(MainActivity.this);
            b.setSmallIcon(R.drawable.ic_stat_voport)
                .setContentTitle("VoPort AI · " + count + " 条未读回复")
                .setContentText("点击查看已完成但尚未阅读的 Agent 回复")
                .setNumber(count)
                .setOnlyAlertOnce(true)
                .setAutoCancel(false)
                .setContentIntent(pi);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                b.setBadgeIconType(Notification.BADGE_ICON_SMALL);
            }
            nm.notify(NOTIF_ID_UNREAD_BADGE, b.build());
        } catch (Exception ignored) {}
    }

    private void openSystemNotificationSettings() {
        try {
            Intent it = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
            it.putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName());
            startActivity(it);
        } catch (Exception ignored) {}
    }

    private void handleOpenIntent(Intent intent) {
        if (intent == null) return;
        String tab = intent.getStringExtra(EXTRA_OPEN_TAB);
        if (tab == null || tab.isEmpty()) return;
        intent.removeExtra(EXTRA_OPEN_TAB);
        pendingOpenTab = tab;
        flushPendingOpenTab();
    }

    private void flushPendingOpenTab() {
        if (!pageLoaded) return;
        final String tab = pendingOpenTab;
        if (tab == null || tab.isEmpty()) return;
        pendingOpenTab = "";
        evalJs("window.onNativeOpenTab && window.onNativeOpenTab(" + jsQuote(tab) + ");");
    }

    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        applyFontScale(newConfig);
        boolean isLandscape = newConfig.orientation == Configuration.ORIENTATION_LANDSCAPE;
        evalJs("window.onNativeOrientationChanged && window.onNativeOrientationChanged(" + isLandscape + ");");
        evalJs("window.onSystemThemeChanged && window.onSystemThemeChanged();");
    }

    private String screenTimeoutMode = "system";
    private int screenTimeoutMinutes = 5;
    private final Handler screenTimeoutHandler = new Handler(Looper.getMainLooper());
    private final Runnable clearCustomKeepOnRunnable = () -> {
        if (!deskModeEnabled && "custom".equals(screenTimeoutMode)) {
            setWindowKeepScreenOn(false);
        }
    };

    private void setWindowKeepScreenOn(boolean keepOn) {
        Window win = getWindow();
        if (win != null) {
            if (keepOn) {
                win.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            } else {
                win.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            }
        }
        if (webView != null) {
            webView.setKeepScreenOn(keepOn);
        }
    }

    private void applyScreenTimeoutPolicy() {
        runOnUiThread(() -> {
            screenTimeoutHandler.removeCallbacks(clearCustomKeepOnRunnable);
            if (deskModeEnabled) {
                setWindowKeepScreenOn(true);
                return;
            }
            if ("never".equals(screenTimeoutMode)) {
                setWindowKeepScreenOn(true);
            } else if ("custom".equals(screenTimeoutMode)) {
                setWindowKeepScreenOn(true);
                long delayMs = Math.max(1, screenTimeoutMinutes) * 60_000L;
                screenTimeoutHandler.postDelayed(clearCustomKeepOnRunnable, delayMs);
            } else {
                setWindowKeepScreenOn(false);
            }
        });
    }

    @Override
    public boolean dispatchTouchEvent(MotionEvent ev) {
        if (ev != null && ev.getAction() == MotionEvent.ACTION_DOWN
                && !deskModeEnabled && "custom".equals(screenTimeoutMode)) {
            applyScreenTimeoutPolicy();
        }
        return super.dispatchTouchEvent(ev);
    }

    @SuppressWarnings("deprecation")
    private synchronized void acquireDeskWakeLock() {
        try {
            if (deskWakeLock == null) {
                PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
                if (pm != null) {
                    deskWakeLock = pm.newWakeLock(
                        PowerManager.SCREEN_BRIGHT_WAKE_LOCK | PowerManager.ON_AFTER_RELEASE,
                        "voport:desk_immersive"
                    );
                    deskWakeLock.setReferenceCounted(false);
                }
            }
            if (deskWakeLock != null && !deskWakeLock.isHeld()) {
                deskWakeLock.acquire();
            }
        } catch (Exception ignored) {
        }
    }

    private synchronized void releaseDeskWakeLock() {
        try {
            if (deskWakeLock != null && deskWakeLock.isHeld()) {
                deskWakeLock.release();
            }
        } catch (Exception ignored) {
        }
    }

    @SuppressWarnings("deprecation")
    private void applyDeskMode(boolean enabled, String orientationMode) {
        deskModeEnabled = enabled;
        if (orientationMode != null && !orientationMode.isEmpty()) {
            deskOrientationMode = orientationMode;
        }
        runOnUiThread(() -> {
            Window win = getWindow();
            if (enabled) {
                win.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                if (webView != null) {
                    webView.setKeepScreenOn(true);
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
                    setShowWhenLocked(true);
                    setTurnScreenOn(true);
                } else {
                    win.addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED);
                }
                acquireDeskWakeLock();
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                    WindowManager.LayoutParams lp = win.getAttributes();
                    lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
                    win.setAttributes(lp);
                    // Re-assert FLAG_KEEP_SCREEN_ON after setAttributes so OEMs never drop it
                    win.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    WindowInsetsController ctrl = win.getInsetsController();
                    if (ctrl != null) {
                        ctrl.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                        ctrl.hide(WindowInsets.Type.statusBars() | WindowInsets.Type.navigationBars());
                    }
                } else {
                    win.getDecorView().setSystemUiVisibility(
                        View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                            | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                            | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_FULLSCREEN
                    );
                }
                String mode = orientationMode != null ? orientationMode : deskOrientationMode;
                if ("landscape".equals(mode)) {
                    setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
                } else if ("portrait".equals(mode)) {
                    setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
                } else {
                    setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_FULL_SENSOR);
                }
            } else {
                releaseDeskWakeLock();
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
                    setShowWhenLocked(false);
                    setTurnScreenOn(false);
                } else {
                    win.clearFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED);
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    WindowInsetsController ctrl = win.getInsetsController();
                    if (ctrl != null) {
                        ctrl.show(WindowInsets.Type.statusBars() | WindowInsets.Type.navigationBars());
                    }
                } else {
                    win.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_VISIBLE);
                }
                setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
                applyScreenTimeoutPolicy();
            }
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (prefs != null) {
            screenTimeoutMode = prefs.getString("screen_timeout_mode", "system");
            try {
                screenTimeoutMinutes = Math.max(1, Integer.parseInt(prefs.getString("screen_timeout_min", "5")));
            } catch (Exception ignored) {
                screenTimeoutMinutes = 5;
            }
        }
        if (deskModeEnabled) {
            applyDeskMode(true, deskOrientationMode);
        } else {
            applyScreenTimeoutPolicy();
        }
    }

    @Override
    protected void onPause() {
        screenTimeoutHandler.removeCallbacks(clearCustomKeepOnRunnable);
        releaseDeskWakeLock();
        super.onPause();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus && deskModeEnabled) {
            applyDeskMode(true, deskOrientationMode);
        }
    }

    private void applyFontScale(Configuration cfg) {
        if (webView == null || cfg == null) return;
        float scale = cfg.fontScale;
        if (scale < 0.85f) scale = 0.85f;
        if (scale > 1.35f) scale = 1.35f;
        webView.getSettings().setTextZoom(Math.round(scale * 100f));
    }

    private String resolveActiveAppIconChoice() {
        try {
            PackageManager pm = getApplicationContext().getPackageManager();
            int bgState = pm.getComponentEnabledSetting(new ComponentName(getPackageName(), ALIAS_BLACKGOLD));
            if (bgState == PackageManager.COMPONENT_ENABLED_STATE_ENABLED) {
                return "blackgold";
            }
            int pxState = pm.getComponentEnabledSetting(new ComponentName(getPackageName(), ALIAS_PIXEL));
            if (pxState == PackageManager.COMPONENT_ENABLED_STATE_ENABLED) {
                return "pixel";
            }
            int defState = pm.getComponentEnabledSetting(new ComponentName(getPackageName(), ALIAS_CERULEAN));
            if (defState == PackageManager.COMPONENT_ENABLED_STATE_ENABLED
                    || defState == PackageManager.COMPONENT_ENABLED_STATE_DEFAULT) {
                return "cerulean";
            }
        } catch (Exception ignored) {
        }
        return prefs != null ? prefs.getString("app_icon", "cerulean") : "cerulean";
    }

    private boolean applyAppIconChoice(String choice) {
        String norm = "cerulean";
        if ("blackgold".equals(choice)) {
            norm = "blackgold";
        } else if ("pixel".equals(choice)) {
            norm = "pixel";
        }
        String targetAlias = ALIAS_CERULEAN;
        if ("blackgold".equals(norm)) {
            targetAlias = ALIAS_BLACKGOLD;
        } else if ("pixel".equals(norm)) {
            targetAlias = ALIAS_PIXEL;
        }
        try {
            PackageManager pm = getApplicationContext().getPackageManager();
            String pkg = getPackageName();
            String[] allAliases = new String[] { ALIAS_CERULEAN, ALIAS_BLACKGOLD, ALIAS_PIXEL };
            // Enable the newly chosen launcher alias FIRST so the launcher never drops the icon
            pm.setComponentEnabledSetting(
                new ComponentName(pkg, targetAlias),
                PackageManager.COMPONENT_ENABLED_STATE_ENABLED,
                PackageManager.DONT_KILL_APP
            );
            for (String alias : allAliases) {
                if (!alias.equals(targetAlias)) {
                    pm.setComponentEnabledSetting(
                        new ComponentName(pkg, alias),
                        PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
                        PackageManager.DONT_KILL_APP
                    );
                }
            }
            if (prefs != null) {
                prefs.edit().putString("app_icon", norm).apply();
            }
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    @Override
    public void onBackPressed() {
        if (webView != null && pageLoaded) {
            webView.evaluateJavascript(
                "(function(){ return !!(window.onAndroidBack && window.onAndroidBack()); })()",
                value -> {
                    if (!"true".equals(value)) {
                        finish();
                    }
                }
            );
        } else {
            super.onBackPressed();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_RECORD_AUDIO) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            evalJs("window.onAudioPermissionResult && window.onAudioPermissionResult(" + granted + ");");
        } else if (requestCode == REQ_CAMERA) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            boolean shouldLaunch = pendingQrScan;
            pendingQrScan = false;
            if (granted && shouldLaunch) {
                launchQrScanActivity();
            } else if (!granted) {
                evalJs("window.onNativeQrError && window.onNativeQrError(" + jsQuote("未授予相机权限，无法扫描配对二维码") + ");");
            }
        } else if (requestCode == REQ_MEDIA_IMAGES) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            evalJs("window.onMediaPermissionResult && window.onMediaPermissionResult(" + granted + ");");
        } else if (requestCode == REQ_POST_NOTIFICATIONS) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            evalJs("window.onNotificationPermissionResult && window.onNotificationPermissionResult(" + granted + ");");
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_NATIVE_PICK_FILE) {
            if (resultCode == RESULT_OK && data != null && data.getData() != null) {
                Uri uri = data.getData();
                String fname = resolveDisplayName(uri);
                String thumb = buildThumbDataUrl(uri, 144);
                String reqId = "pick_" + System.currentTimeMillis();
                evalJs("window.onNativeFilePicked && window.onNativeFilePicked("
                    + jsQuote(reqId) + "," + jsQuote(fname) + "," + jsQuote(thumb) + ");");
                streamUriUpload(reqId, pendingUploadBaseUrl, pendingUploadToken, uri, fname, thumb);
            }
            return;
        }
        if (requestCode == REQ_FILE_CHOOSER) {
            ValueCallback<Uri[]> cb = filePathCallback;
            filePathCallback = null;
            if (cb != null) {
                Uri[] results = null;
                if (resultCode == RESULT_OK && data != null) {
                    if (data.getClipData() != null && data.getClipData().getItemCount() > 0) {
                        int n = data.getClipData().getItemCount();
                        results = new Uri[n];
                        for (int i = 0; i < n; i++) {
                            results[i] = data.getClipData().getItemAt(i).getUri();
                        }
                    } else if (data.getData() != null) {
                        results = new Uri[] { data.getData() };
                    }
                }
                cb.onReceiveValue(results);
            }
            return;
        }
        if (requestCode == REQ_QR_SCAN) {
            if (resultCode == RESULT_OK && data != null) {
                String qrText = data.getStringExtra(QrScanActivity.EXTRA_QR_TEXT);
                if (qrText != null && !qrText.isEmpty()) {
                    try {
                        JSONObject payload = new JSONObject();
                        payload.put("text", qrText);
                        evalJs("window.onNativeQrResult && window.onNativeQrResult(" + jsQuote(payload.toString()) + ");");
                    } catch (Exception e) {
                        evalJs("window.onNativeQrError && window.onNativeQrError(" + jsQuote("解析扫码结果失败") + ");");
                    }
                }
            } else if (data != null) {
                String err = data.getStringExtra(QrScanActivity.EXTRA_QR_ERROR);
                if (err != null && !err.isEmpty()) {
                    evalJs("window.onNativeQrError && window.onNativeQrError(" + jsQuote(err) + ");");
                }
            }
        }
    }

    @SuppressWarnings("deprecation")
    private void launchQrScanActivity() {
        runOnUiThread(() -> {
            try {
                Intent intent = new Intent(MainActivity.this, QrScanActivity.class);
                startActivityForResult(intent, REQ_QR_SCAN);
            } catch (Exception e) {
                evalJs("window.onNativeQrError && window.onNativeQrError("
                    + jsQuote("无法启动扫码页面：" + (e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName())) + ");");
            }
        });
    }

    @Override
    protected void onDestroy() {
        deskModeEnabled = false;
        releaseDeskWakeLock();
        isRecording.set(false);
        if (soundEngine != null) {
            soundEngine.close();
        }
        executor.shutdownNow();
        if (webView != null) {
            webView.destroy();
        }
        super.onDestroy();
    }

    private boolean isSystemDarkMode() {
        int mode = getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK;
        return mode == Configuration.UI_MODE_NIGHT_YES;
    }

    private void applySystemBarAppearance(boolean isDark) {
        runOnUiThread(() -> {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                WindowInsetsController ctrl = getWindow().getInsetsController();
                if (ctrl != null) {
                    int mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                    ctrl.setSystemBarsAppearance(isDark ? 0 : mask, mask);
                }
            }
            if (webView != null) {
                webView.setBackgroundColor(isDark ? Color.parseColor("#0C1014") : Color.parseColor("#F3F4F0"));
            }
        });
    }

    private void pushInsetsToJs() {
        if (!pageLoaded) return;
        final float t = lastInsetTopDp;
        final float navB = lastInsetNavBottomDp;
        final float imeB = lastInsetImeBottomDp;
        evalJs("window.onNativeInsets && window.onNativeInsets(" + t + "," + navB + "," + imeB + ");");
    }

    private void evalJs(String script) {
        runOnUiThread(() -> {
            if (webView != null) {
                webView.evaluateJavascript(script, null);
            }
        });
    }

    private static String jsQuote(String s) {
        if (s == null) return "\"\"";
        return JSONObject.quote(s);
    }

    private boolean hasReadImagesPermission() {
        if (Build.VERSION.SDK_INT >= 33) {
            return checkSelfPermission("android.permission.READ_MEDIA_IMAGES") == PackageManager.PERMISSION_GRANTED;
        }
        return checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED;
    }

    private String resolveDisplayName(Uri uri) {
        String name = "attachment";
        try (Cursor c = getContentResolver().query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                int idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) {
                    String n = c.getString(idx);
                    if (n != null && !n.trim().isEmpty()) name = n.trim();
                }
            }
        } catch (Exception ignored) {}
        return name;
    }

    private String buildThumbDataUrl(Uri uri, int targetPx) {
        try {
            Bitmap bmp = null;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                try {
                    bmp = getContentResolver().loadThumbnail(uri, new Size(targetPx, targetPx), null);
                } catch (Exception ignored) {}
            }
            if (bmp == null) {
                BitmapFactory.Options bounds = new BitmapFactory.Options();
                bounds.inJustDecodeBounds = true;
                try (InputStream is = getContentResolver().openInputStream(uri)) {
                    if (is != null) BitmapFactory.decodeStream(is, null, bounds);
                }
                if (bounds.outWidth > 0 && bounds.outHeight > 0) {
                    int scale = 1;
                    while ((bounds.outWidth / (scale * 2)) >= targetPx && (bounds.outHeight / (scale * 2)) >= targetPx) {
                        scale *= 2;
                    }
                    BitmapFactory.Options opts = new BitmapFactory.Options();
                    opts.inSampleSize = scale;
                    try (InputStream is = getContentResolver().openInputStream(uri)) {
                        if (is != null) bmp = BitmapFactory.decodeStream(is, null, opts);
                    }
                }
            }
            if (bmp == null) return "";
            ByteArrayOutputStream baos = new ByteArrayOutputStream();
            bmp.compress(Bitmap.CompressFormat.JPEG, 72, baos);
            bmp.recycle();
            return "data:image/jpeg;base64," + Base64.encodeToString(baos.toByteArray(), Base64.NO_WRAP);
        } catch (Exception ignored) {
            return "";
        }
    }

    private void streamUriUpload(String reqId, String baseUrl, String token, Uri uri, String fileName, String thumb) {
        executor.execute(() -> {
            HttpURLConnection conn = null;
            try {
                ByteArrayOutputStream rawBuf = new ByteArrayOutputStream();
                try (InputStream in = getContentResolver().openInputStream(uri)) {
                    if (in == null) throw new Exception("无法读取所选文件");
                    byte[] tmp = new byte[16384];
                    int n;
                    int total = 0;
                    while ((n = in.read(tmp)) >= 0) {
                        total += n;
                        if (total > 20 * 1024 * 1024) throw new Exception("单个附件不能超过 20 MB");
                        rawBuf.write(tmp, 0, n);
                    }
                }
                byte[] bytes = rawBuf.toByteArray();
                String safeName = java.net.URLEncoder.encode(fileName != null ? fileName : "attachment.jpg", "UTF-8");
                String uploadUrl = baseUrl + "/api/attachments/upload-raw?filename=" + safeName;
                String mime = getContentResolver().getType(uri);
                if (mime == null || mime.isEmpty()) mime = "application/octet-stream";

                URL url = new URL(uploadUrl);
                conn = (HttpURLConnection) url.openConnection();
                conn.setRequestMethod("POST");
                conn.setConnectTimeout(6000);
                conn.setReadTimeout(35000);
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", mime);
                if (token != null && !token.isEmpty()) {
                    conn.setRequestProperty("X-VoPort-Token", token);
                }
                String cid = prefs.getString("voport_client_id", "");
                if (cid == null || cid.isEmpty()) {
                    cid = "and_" + java.util.UUID.randomUUID().toString().replace("-", "").substring(0, 16);
                    prefs.edit().putString("voport_client_id", cid).apply();
                }
                conn.setRequestProperty("X-VoPort-Client-Id", cid);
                try {
                    String modelName = android.os.Build.MODEL != null ? android.os.Build.MODEL : "Android";
                    conn.setRequestProperty("X-VoPort-Client-Name", java.net.URLEncoder.encode(modelName, "UTF-8").replace("+", "%20"));
                    conn.setRequestProperty("X-VoPort-Client-Version", java.net.URLEncoder.encode(getClientVersionLabel(), "UTF-8").replace("+", "%20"));
                } catch (Exception ignored) {}
                conn.setFixedLengthStreamingMode(bytes.length);
                try (OutputStream os = conn.getOutputStream()) {
                    os.write(bytes);
                }
                int status = conn.getResponseCode();
                boolean ok = status >= 200 && status < 300;
                InputStream respIn = ok ? conn.getInputStream() : conn.getErrorStream();
                String resp = readAll(respIn);
                evalJs("window.onNativeAttachmentUploaded && window.onNativeAttachmentUploaded("
                    + jsQuote(reqId) + "," + ok + "," + status + "," + jsQuote(resp) + ",\"\"," + jsQuote(thumb != null ? thumb : "") + ");");
            } catch (Exception e) {
                evalJs("window.onNativeAttachmentUploaded && window.onNativeAttachmentUploaded("
                    + jsQuote(reqId) + ",false,0,\"\"," + jsQuote(e.getMessage() != null ? e.getMessage() : "上传失败") + ",\"\");");
            } finally {
                if (conn != null) conn.disconnect();
            }
        });
    }

    private String getClientVersionLabel() {
        try {
            android.content.pm.PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
            String vn = (pi.versionName != null && !pi.versionName.isEmpty()) ? pi.versionName : "1.5.0";
            long code = Build.VERSION.SDK_INT >= 28 ? pi.getLongVersionCode() : pi.versionCode;
            return code > 0 ? ("v" + vn + " (b" + code + ")") : ("v" + vn);
        } catch (Exception ignored) {
            return "v1.5.0";
        }
    }

    private static String readAll(InputStream in) throws Exception {
        if (in == null) return "";
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        while ((n = in.read(buf)) >= 0) {
            out.write(buf, 0, n);
        }
        return out.toString(StandardCharsets.UTF_8.name());
    }

    private final class NativeBridge {
        private boolean isTrustedBridgeCaller() {
            // Read volatile main-frame URL without blocking JavaBridge on the UI thread
            // (runOnUiThread + CountDownLatch deadlocks synchronous JS calls on Android WebView).
            String u = currentMainFrameUrl;
            return u != null && u.startsWith("file:///android_asset/www/");
        }

        @JavascriptInterface
        public String getI18nPackJson() {
            if (!isTrustedBridgeCaller()) return "";
            try (InputStream is = getAssets().open("www/i18n/voport_i18n.json")) {
                return readAll(is);
            } catch (Exception ignored) {
                return "";
            }
        }

        @JavascriptInterface
        public boolean isSystemDark() {
            return isSystemDarkMode();
        }

        @JavascriptInterface
        public String getSystemLocale() {
            try {
                java.util.Locale loc = getResources().getConfiguration().getLocales().get(0);
                if (loc != null) return loc.toLanguageTag();
            } catch (Exception ignored) {}
            return java.util.Locale.getDefault().toLanguageTag();
        }

        @JavascriptInterface
        public void setSystemBars(boolean isDark) {
            applySystemBarAppearance(isDark);
        }

        @JavascriptInterface
        public void setSystemBarsWithBg(boolean isDark, String bgHex) {
            applySystemBarAppearance(isDark);
            runOnUiThread(() -> {
                if (webView != null && bgHex != null && bgHex.startsWith("#")) {
                    try {
                        webView.setBackgroundColor(Color.parseColor(bgHex));
                    } catch (Exception ignored) {}
                }
            });
        }

        @JavascriptInterface
        public String getPref(String key, String fallback) {
            if (!isTrustedBridgeCaller()) return fallback != null ? fallback : "";
            return prefs.getString(key, fallback);
        }

        @JavascriptInterface
        public void setPref(String key, String value) {
            if (!isTrustedBridgeCaller()) return;
            prefs.edit().putString(key, value).apply();
        }

        @JavascriptInterface
        public void haptic(String kind) {
            runOnUiThread(() -> {
                if (webView == null) return;
                int code = HapticFeedbackConstants.KEYBOARD_TAP;
                if ("heavy".equals(kind)) {
                    code = HapticFeedbackConstants.LONG_PRESS;
                } else if ("success".equals(kind) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    code = HapticFeedbackConstants.CONFIRM;
                }
                webView.performHapticFeedback(code);
            });
        }

        @JavascriptInterface
        public void httpRequest(String id, String method, String urlStr, String bodyJson, int timeoutMs) {
            httpRequestWithToken(id, method, urlStr, bodyJson, timeoutMs, "");
        }

        @JavascriptInterface
        public void httpRequestWithToken(String id, String method, String urlStr, String bodyJson, int timeoutMs, String token) {
            if (!isTrustedBridgeCaller()) return;
            executor.execute(() -> {
                HttpURLConnection conn = null;
                try {
                    URL url = new URL(urlStr);
                    conn = (HttpURLConnection) url.openConnection();
                    conn.setRequestMethod(method);
                    conn.setConnectTimeout(Math.min(timeoutMs, 5000));
                    conn.setReadTimeout(timeoutMs);
                    conn.setUseCaches(false);
                    if (token != null && !token.isEmpty()) {
                        conn.setRequestProperty("X-VoPort-Token", token);
                    }
                    String cid = prefs.getString("voport_client_id", "");
                    if (cid == null || cid.isEmpty()) {
                        cid = "and_" + java.util.UUID.randomUUID().toString().replace("-", "").substring(0, 16);
                        prefs.edit().putString("voport_client_id", cid).apply();
                    }
                    conn.setRequestProperty("X-VoPort-Client-Id", cid);
                    try {
                        String modelName = android.os.Build.MODEL != null ? android.os.Build.MODEL : "Android";
                        conn.setRequestProperty("X-VoPort-Client-Name", java.net.URLEncoder.encode(modelName, "UTF-8").replace("+", "%20"));
                        conn.setRequestProperty("X-VoPort-Client-Version", java.net.URLEncoder.encode(getClientVersionLabel(), "UTF-8").replace("+", "%20"));
                    } catch (Exception ignored) {}
                    if (bodyJson != null && !bodyJson.isEmpty()) {
                        conn.setDoOutput(true);
                        conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                        byte[] bytes = bodyJson.getBytes(StandardCharsets.UTF_8);
                        conn.setFixedLengthStreamingMode(bytes.length);
                        try (OutputStream os = conn.getOutputStream()) {
                            os.write(bytes);
                        }
                    }
                    int status = conn.getResponseCode();
                    boolean ok = status >= 200 && status < 300;
                    InputStream is = ok ? conn.getInputStream() : conn.getErrorStream();
                    String resp = readAll(is);
                    evalJs("window.onNativeHttpResult && window.onNativeHttpResult("
                        + jsQuote(id) + "," + ok + "," + status + "," + jsQuote(resp) + ",\"\");");
                } catch (Exception e) {
                    evalJs("window.onNativeHttpResult && window.onNativeHttpResult("
                        + jsQuote(id) + ",false,0,\"\"," + jsQuote(e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName()) + ");");
                } finally {
                    if (conn != null) conn.disconnect();
                }
            });
        }

        @JavascriptInterface
        public void startQrScan() {
            if (!isTrustedBridgeCaller()) return;
            if (!getPackageManager().hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
                evalJs("window.onNativeQrError && window.onNativeQrError(" + jsQuote("当前设备没有可用的摄像头") + ");");
                return;
            }
            if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
                pendingQrScan = true;
                runOnUiThread(() -> requestPermissions(new String[]{Manifest.permission.CAMERA}, REQ_CAMERA));
                return;
            }
            launchQrScanActivity();
        }

        @JavascriptInterface
        public void discoverLan(int port, int timeoutMs) {
            if (!isTrustedBridgeCaller()) return;
            executor.execute(() -> {
                JSONArray foundArr = new JSONArray();
                Set<String> seenHosts = new LinkedHashSet<>();
                DatagramSocket sock = null;
                try {
                    sock = new DatagramSocket();
                    sock.setBroadcast(true);
                    sock.setSoTimeout(Math.max(300, Math.min(timeoutMs, 2500)));

                    byte[] probe = "APV1_MOBILE_DISC".getBytes(StandardCharsets.US_ASCII);
                    Set<InetAddress> targets = new LinkedHashSet<>();
                    targets.add(InetAddress.getByName("255.255.255.255"));
                    try {
                        Enumeration<NetworkInterface> ifaces = NetworkInterface.getNetworkInterfaces();
                        while (ifaces != null && ifaces.hasMoreElements()) {
                            NetworkInterface nif = ifaces.nextElement();
                            if (!nif.isUp() || nif.isLoopback()) continue;
                            for (InterfaceAddress ia : nif.getInterfaceAddresses()) {
                                if (ia.getBroadcast() != null) {
                                    targets.add(ia.getBroadcast());
                                }
                            }
                        }
                    } catch (Exception ignored) {}

                    for (InetAddress target : targets) {
                        try {
                            sock.send(new DatagramPacket(probe, probe.length, target, port));
                        } catch (Exception ignored) {}
                    }

                    long deadline = System.currentTimeMillis() + Math.max(400, timeoutMs);
                    byte[] buf = new byte[1024];
                    while (System.currentTimeMillis() < deadline) {
                        DatagramPacket pkt = new DatagramPacket(buf, buf.length);
                        try {
                            sock.receive(pkt);
                            String text = new String(pkt.getData(), 0, pkt.getLength(), StandardCharsets.UTF_8);
                            JSONObject obj = new JSONObject(text);
                            String discService = obj.optString("service");
                            if ("voport-mobile".equals(discService) || "ai-passport-mobile".equals(discService)) {
                                int httpPort = obj.optInt("port", 8768);
                                String hostname = obj.optString("hostname", "Host");
                                String osName = obj.optString("os", "Desktop");
                                String senderIp = pkt.getAddress().getHostAddress();
                                if (senderIp != null && !senderIp.isEmpty()) {
                                    String hp = senderIp + ":" + httpPort;
                                    if (seenHosts.add(hp)) {
                                        JSONObject entry = new JSONObject();
                                        entry.put("host", hp);
                                        entry.put("hostname", hostname);
                                        entry.put("os", osName);
                                        foundArr.put(entry);
                                    }
                                }
                                JSONArray ips = obj.optJSONArray("ips");
                                if (ips != null) {
                                    for (int i = 0; i < ips.length(); i++) {
                                        String ip = ips.optString(i, "");
                                        if (!ip.isEmpty()) {
                                            String hp = ip + ":" + httpPort;
                                            if (seenHosts.add(hp)) {
                                                JSONObject entry = new JSONObject();
                                                entry.put("host", hp);
                                                entry.put("hostname", hostname);
                                                entry.put("os", osName);
                                                foundArr.put(entry);
                                            }
                                        }
                                    }
                                }
                            }
                        } catch (Exception ignored) {
                            break;
                        }
                    }
                } catch (Exception ignored) {
                } finally {
                    if (sock != null) sock.close();
                }
                evalJs("window.onNativeDiscoverResult && window.onNativeDiscoverResult(" + jsQuote(foundArr.toString()) + ");");
            });
        }

        @JavascriptInterface
        public boolean startAudioCapture() {
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                runOnUiThread(() -> requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_RECORD_AUDIO));
                return false;
            }
            if (!isRecording.compareAndSet(false, true)) {
                return true;
            }

            pcmStream = new ByteArrayOutputStream(SAMPLE_RATE * 2 * 10);
            recordThread = new Thread(() -> {
                AudioRecord recorder = null;
                try {
                    int minBuf = AudioRecord.getMinBufferSize(
                        SAMPLE_RATE,
                        AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT
                    );
                    int bufBytes = Math.max(minBuf, 4096);
                    recorder = new AudioRecord(
                        MediaRecorder.AudioSource.VOICE_RECOGNITION,
                        SAMPLE_RATE,
                        AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT,
                        bufBytes
                    );
                    if (recorder.getState() != AudioRecord.STATE_INITIALIZED) {
                        recorder.release();
                        recorder = new AudioRecord(
                            MediaRecorder.AudioSource.MIC,
                            SAMPLE_RATE,
                            AudioFormat.CHANNEL_IN_MONO,
                            AudioFormat.ENCODING_PCM_16BIT,
                            bufBytes
                        );
                    }
                    recorder.startRecording();
                    byte[] chunk = new byte[1920]; // ~60ms at 16kHz 16-bit mono
                    long startMs = System.currentTimeMillis();
                    while (isRecording.get()) {
                        int read = recorder.read(chunk, 0, chunk.length);
                        if (read > 0) {
                            pcmStream.write(chunk, 0, read);
                            double sumSq = 0;
                            int samples = read / 2;
                            for (int i = 0; i + 1 < read; i += 2) {
                                short s = (short) ((chunk[i] & 0xFF) | (chunk[i + 1] << 8));
                                sumSq += (double) s * s;
                            }
                            double rms = samples > 0 ? Math.sqrt(sumSq / samples) / 14000.0 : 0.0;
                            double norm = Math.min(1.0, Math.max(0.0, rms));
                            long elapsed = System.currentTimeMillis() - startMs;
                            evalJs("window.onAudioLevel && window.onAudioLevel(" + norm + "," + elapsed + ");");
                            if (elapsed >= MAX_RECORD_MS) {
                                isRecording.set(false);
                                break;
                            }
                        }
                    }
                } catch (Exception ignored) {
                } finally {
                    if (recorder != null) {
                        try { recorder.stop(); } catch (Exception ignored) {}
                        try { recorder.release(); } catch (Exception ignored) {}
                    }
                }
            }, "AudioCaptureThread");
            recordThread.start();
            return true;
        }

        @JavascriptInterface
        public void cancelAudioCapture() {
            executor.execute(() -> {
                isRecording.set(false);
                Thread t = recordThread;
                if (t != null) {
                    try { t.join(1500); } catch (InterruptedException ignored) {}
                }
                pcmStream = null;
            });
        }

        @JavascriptInterface
        public void setDeskMode(boolean enabled, String orientationMode) {
            applyDeskMode(enabled, orientationMode);
        }

        @JavascriptInterface
        public void setScreenTimeoutPolicy(String mode, int minutes) {
            String m = ("custom".equals(mode) || "never".equals(mode)) ? mode : "system";
            int mins = Math.max(1, Math.min(120, minutes));
            screenTimeoutMode = m;
            screenTimeoutMinutes = mins;
            if (prefs != null) {
                prefs.edit()
                    .putString("screen_timeout_mode", m)
                    .putString("screen_timeout_min", String.valueOf(mins))
                    .apply();
            }
            applyScreenTimeoutPolicy();
        }

        @JavascriptInterface
        public void playSoundCue(String pack, String cue) {
            if (soundEngine != null) {
                boolean allowVibrate = prefs == null || !"0".equals(prefs.getString("haptic_enabled", "1"));
                soundEngine.play(pack, cue, allowVibrate);
            }
        }

        @JavascriptInterface
        public boolean hasMediaPermission() {
            return hasReadImagesPermission();
        }

        @JavascriptInterface
        public void requestMediaPermission() {
            runOnUiThread(() -> {
                if (Build.VERSION.SDK_INT >= 33) {
                    requestPermissions(new String[]{"android.permission.READ_MEDIA_IMAGES"}, REQ_MEDIA_IMAGES);
                } else {
                    requestPermissions(new String[]{Manifest.permission.READ_EXTERNAL_STORAGE}, REQ_MEDIA_IMAGES);
                }
            });
        }

        @JavascriptInterface
        public boolean hasNotificationPermission() {
            return notificationsAllowed();
        }

        @JavascriptInterface
        public void requestNotificationPermission() {
            runOnUiThread(() -> {
                if (Build.VERSION.SDK_INT >= 33) {
                    requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, REQ_POST_NOTIFICATIONS);
                } else {
                    openSystemNotificationSettings();
                }
            });
        }

        @JavascriptInterface
        public void openNotificationSettings() {
            runOnUiThread(() -> openSystemNotificationSettings());
        }

        @JavascriptInterface
        public void setUnreadBadgeCount(int count) {
            executor.execute(() -> applyAppUnreadBadge(count));
        }

        /** kind = "start" | "finish"; one stable notification id per session+kind. */
        @JavascriptInterface
        public void showTaskNotification(String kind, String title, String body, String sessionId) {
            if (!notificationsAllowed()) return;
            try {
                final boolean finish = "finish".equals(kind);
                final String channel = finish ? CHANNEL_TASK_FINISH : CHANNEL_TASK_START;
                final String text = body == null ? "" : body;
                Intent it = new Intent(MainActivity.this, MainActivity.class);
                it.putExtra(EXTRA_OPEN_TAB, "activity");
                it.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
                int piFlags = PendingIntent.FLAG_UPDATE_CURRENT;
                if (Build.VERSION.SDK_INT >= 23) piFlags |= PendingIntent.FLAG_IMMUTABLE;
                PendingIntent pi = PendingIntent.getActivity(MainActivity.this, 0, it, piFlags);
                Notification.Builder b = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                    ? new Notification.Builder(MainActivity.this, channel)
                    : new Notification.Builder(MainActivity.this);
                b.setSmallIcon(R.drawable.ic_stat_voport)
                    .setContentTitle(title == null || title.isEmpty() ? "VoPort" : title)
                    .setContentText(text)
                    .setStyle(new Notification.BigTextStyle().bigText(text))
                    .setContentIntent(pi)
                    .setAutoCancel(true)
                    .setOnlyAlertOnce(true)
                    .setCategory(Notification.CATEGORY_STATUS)
                    .setWhen(System.currentTimeMillis())
                    .setShowWhen(true);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
                    b.setVisibility(Notification.VISIBILITY_PUBLIC);
                }
                NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
                if (nm == null) return;
                int id = ((sessionId == null ? "test" : sessionId).hashCode() & 0x3fffffff)
                    | (finish ? 0x40000000 : 0);
                nm.notify(id, b.build());
            } catch (Exception ignored) {}
        }

        @JavascriptInterface
        public void listRecentPhotos(int limit) {
            executor.execute(() -> {
                JSONArray arr = new JSONArray();
                if (!hasReadImagesPermission()) {
                    evalJs("window.onNativeRecentPhotos && window.onNativeRecentPhotos(\"[]\", false);");
                    return;
                }
                int cap = Math.max(6, Math.min(limit > 0 ? limit : 24, 36));
                String[] proj = new String[]{
                    MediaStore.Images.Media._ID,
                    MediaStore.Images.Media.DISPLAY_NAME,
                    MediaStore.Images.Media.SIZE
                };
                try (Cursor c = getContentResolver().query(
                    MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                    proj,
                    null,
                    null,
                    MediaStore.Images.Media.DATE_ADDED + " DESC"
                )) {
                    if (c != null) {
                        int idCol = c.getColumnIndexOrThrow(MediaStore.Images.Media._ID);
                        int nameCol = c.getColumnIndexOrThrow(MediaStore.Images.Media.DISPLAY_NAME);
                        int sizeCol = c.getColumnIndexOrThrow(MediaStore.Images.Media.SIZE);
                        int count = 0;
                        while (c.moveToNext() && count < cap) {
                            long id = c.getLong(idCol);
                            String name = c.getString(nameCol);
                            long size = c.getLong(sizeCol);
                            Uri contentUri = ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id);
                            String thumb = buildThumbDataUrl(contentUri, 160);
                            if (thumb.isEmpty()) continue;
                            JSONObject item = new JSONObject();
                            item.put("id", String.valueOf(id));
                            item.put("uri", contentUri.toString());
                            item.put("name", name != null ? name : ("IMG_" + id + ".jpg"));
                            item.put("size", size);
                            item.put("thumb", thumb);
                            arr.put(item);
                            count++;
                        }
                    }
                } catch (Exception ignored) {}
                evalJs("window.onNativeRecentPhotos && window.onNativeRecentPhotos(" + jsQuote(arr.toString()) + ", true);");
            });
        }

        @JavascriptInterface
        public void uploadContentUri(String reqId, String baseUrl, String token, String uriStr, String fileName, String thumb) {
            if (!isTrustedBridgeCaller()) return;
            try {
                Uri uri = Uri.parse(uriStr);
                streamUriUpload(reqId, baseUrl, token, uri, fileName, thumb);
            } catch (Exception e) {
                evalJs("window.onNativeAttachmentUploaded && window.onNativeAttachmentUploaded("
                    + jsQuote(reqId) + ",false,0,\"\"," + jsQuote(e.getMessage() != null ? e.getMessage() : "无效文件") + ",\"\");");
            }
        }

        @JavascriptInterface
        public void pickSystemFile(String baseUrl, String token) {
            if (!isTrustedBridgeCaller()) return;
            pendingUploadBaseUrl = baseUrl != null ? baseUrl : "";
            pendingUploadToken = token != null ? token : "";
            runOnUiThread(() -> {
                try {
                    Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                    intent.addCategory(Intent.CATEGORY_OPENABLE);
                    intent.setType("*/*");
                    startActivityForResult(Intent.createChooser(intent, "选择照片或文件"), REQ_NATIVE_PICK_FILE);
                } catch (Exception e) {
                    evalJs("window.onNativeAttachmentUploaded && window.onNativeAttachmentUploaded(\"pick\",false,0,\"\"," + jsQuote("无法打开系统文件选择器") + ",\"\");");
                }
            });
        }

        @JavascriptInterface
        public String getAppIconChoice() {
            return resolveActiveAppIconChoice();
        }

        @JavascriptInterface
        public boolean setAppIconChoice(String choice) {
            return applyAppIconChoice(choice);
        }

        @JavascriptInterface
        public String getBatteryInfo() {
            try {
                Intent intent = registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
                if (intent != null) {
                    int level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
                    int scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, 100);
                    int status = intent.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
                    int pct = (level >= 0 && scale > 0) ? Math.max(0, Math.min(100, Math.round((level * 100f) / scale))) : -1;
                    boolean charging = status == BatteryManager.BATTERY_STATUS_CHARGING
                        || status == BatteryManager.BATTERY_STATUS_FULL;
                    JSONObject obj = new JSONObject();
                    obj.put("level", pct);
                    obj.put("charging", charging);
                    return obj.toString();
                }
            } catch (Exception ignored) {
            }
            return "{\"level\":-1,\"charging\":false}";
        }

        @JavascriptInterface
        public String getAppVersion() {
            try {
                android.content.pm.PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
                JSONObject obj = new JSONObject();
                obj.put("versionName", pi.versionName != null ? pi.versionName : "1.4.0");
                long code = Build.VERSION.SDK_INT >= 28 ? pi.getLongVersionCode() : pi.versionCode;
                obj.put("versionCode", code);
                return obj.toString();
            } catch (Exception e) {
                return "{\"versionName\":\"1.4.0\",\"versionCode\":223}";
            }
        }

        @JavascriptInterface
        public void openExternalUrl(String targetUrl) {
            if (!isTrustedBridgeCaller()) return;
            if (targetUrl == null || targetUrl.trim().isEmpty()) return;
            String clean = targetUrl.trim();
            if (!(clean.startsWith("http://") || clean.startsWith("https://"))) return;
            runOnUiThread(() -> {
                try {
                    Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(clean));
                    intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(intent);
                } catch (Exception ignored) {}
            });
        }

        @JavascriptInterface
        public void downloadAndInstallApk(
            String primaryUrl,
            String fallbackUrl,
            String fallbackToken,
            String expectedSha256,
            String versionTag
        ) {
            if (!isTrustedBridgeCaller()) return;
            executor.execute(() -> {
                java.io.File updatesDir = new java.io.File(getCacheDir(), "updates");
                if (!updatesDir.exists()) updatesDir.mkdirs();
                java.io.File outFile = new java.io.File(updatesDir, "VoPort-Android.apk");
                java.io.File tmpFile = new java.io.File(updatesDir, "VoPort-Android.apk.part");

                String exp = expectedSha256 != null ? expectedSha256.trim().toLowerCase() : "";
                if (exp.length() != 64 || !exp.matches("[0-9a-f]{64}")) {
                    evalJs("window.onAppUpdateProgress && window.onAppUpdateProgress("
                        + jsQuote("error") + ",0," + jsQuote("Missing valid SHA-256 checksum") + ");");
                    return;
                }
                String[][] attempts = (fallbackUrl != null && !fallbackUrl.trim().isEmpty())
                    ? new String[][] { { primaryUrl, "" }, { fallbackUrl, fallbackToken != null ? fallbackToken : "" } }
                    : new String[][] { { primaryUrl, "" } };

                Exception lastErr = null;
                boolean downloaded = false;
                for (int idx = 0; idx < attempts.length; idx++) {
                    String tryUrl = attempts[idx][0];
                    String tryToken = attempts[idx][1];
                    if (tryUrl == null || tryUrl.trim().isEmpty()) continue;
                    HttpURLConnection conn = null;
                    try {
                        evalJs("window.onAppUpdateProgress && window.onAppUpdateProgress("
                            + jsQuote("downloading") + ",2," + jsQuote(idx > 0 ? "proxy" : "direct") + ");");
                        URL u = new URL(tryUrl.trim());
                        conn = (HttpURLConnection) u.openConnection();
                        conn.setInstanceFollowRedirects(true);
                        conn.setConnectTimeout(12000);
                        conn.setReadTimeout(45000);
                        conn.setRequestProperty("User-Agent", "VoPort-Android");
                        if (!tryToken.isEmpty()) {
                            conn.setRequestProperty("X-VoPort-Token", tryToken);
                            String cid = prefs.getString("voport_client_id", "");
                            if (cid != null && !cid.isEmpty()) {
                                conn.setRequestProperty("X-VoPort-Client-Id", cid);
                            }
                            try {
                                String modelName = android.os.Build.MODEL != null ? android.os.Build.MODEL : "Android";
                                conn.setRequestProperty("X-VoPort-Client-Name", java.net.URLEncoder.encode(modelName, "UTF-8").replace("+", "%20"));
                                conn.setRequestProperty("X-VoPort-Client-Version", java.net.URLEncoder.encode(getClientVersionLabel(), "UTF-8").replace("+", "%20"));
                            } catch (Exception ignored) {}
                        }
                        int code = conn.getResponseCode();
                        if (code < 200 || code >= 300) {
                            throw new java.io.IOException("HTTP " + code);
                        }
                        long total = conn.getContentLengthLong();
                        java.security.MessageDigest md = java.security.MessageDigest.getInstance("SHA-256");
                        long readBytes = 0;
                        int lastPct = 2;
                        try (InputStream is = conn.getInputStream();
                             java.io.FileOutputStream fos = new java.io.FileOutputStream(tmpFile)) {
                            byte[] buf = new byte[65536];
                            int n;
                            while ((n = is.read(buf)) > 0) {
                                fos.write(buf, 0, n);
                                md.update(buf, 0, n);
                                readBytes += n;
                                if (total > 0) {
                                    int pct = (int) Math.min(99, (readBytes * 100L) / total);
                                    if (pct >= lastPct + 3 || pct == 99) {
                                        lastPct = pct;
                                        evalJs("window.onAppUpdateProgress && window.onAppUpdateProgress("
                                            + jsQuote("downloading") + "," + pct + ",\"\");");
                                    }
                                }
                            }
                        }
                        if (!exp.isEmpty()) {
                            evalJs("window.onAppUpdateProgress && window.onAppUpdateProgress(\"verifying\",100,\"\");");
                            byte[] dig = md.digest();
                            StringBuilder sb = new StringBuilder();
                            for (byte b : dig) sb.append(String.format("%02x", b & 0xff));
                            if (!exp.equals(sb.toString())) {
                                throw new java.io.IOException("SHA-256 mismatch");
                            }
                        }
                        if (outFile.exists()) outFile.delete();
                        if (!tmpFile.renameTo(outFile)) {
                            throw new java.io.IOException("Failed to finalize APK file");
                        }
                        downloaded = true;
                        break;
                    } catch (Exception e) {
                        lastErr = e;
                        try { if (tmpFile.exists()) tmpFile.delete(); } catch (Exception ignored) {}
                    } finally {
                        if (conn != null) conn.disconnect();
                    }
                }

                if (!downloaded) {
                    String errMsg = lastErr != null && lastErr.getMessage() != null ? lastErr.getMessage() : "Download failed";
                    evalJs("window.onAppUpdateProgress && window.onAppUpdateProgress(\"error\",0," + jsQuote(errMsg) + ");");
                    return;
                }

                evalJs("window.onAppUpdateProgress && window.onAppUpdateProgress(\"installing\",100,\"\");");
                runOnUiThread(() -> {
                    try {
                        Uri contentUri = Uri.parse("content://" + ApkFileProvider.AUTHORITY + "/updates/VoPort-Android.apk");
                        Intent installIntent = new Intent(Intent.ACTION_VIEW);
                        installIntent.setDataAndType(contentUri, "application/vnd.android.package-archive");
                        installIntent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                        startActivity(installIntent);
                    } catch (Exception e) {
                        String em = e.getMessage() != null ? e.getMessage() : "Install launch failed";
                        evalJs("window.onAppUpdateProgress && window.onAppUpdateProgress(\"error\",0," + jsQuote(em) + ");");
                    }
                });
            });
        }

        @JavascriptInterface
        public void stopAudioAndUpload(String uploadUrl) {
            stopAudioAndUploadWithToken(uploadUrl, "");
        }

        @JavascriptInterface
        public void stopAudioAndUploadWithToken(String uploadUrl, String token) {
            if (!isTrustedBridgeCaller()) return;
            executor.execute(() -> {
                isRecording.set(false);
                Thread t = recordThread;
                if (t != null) {
                    try { t.join(1500); } catch (InterruptedException ignored) {}
                }
                byte[] pcm = pcmStream != null ? pcmStream.toByteArray() : new byte[0];
                pcmStream = null;

                HttpURLConnection conn = null;
                try {
                    URL url = new URL(uploadUrl);
                    conn = (HttpURLConnection) url.openConnection();
                    conn.setRequestMethod("POST");
                    conn.setConnectTimeout(5000);
                    conn.setReadTimeout(90000);
                    conn.setDoOutput(true);
                    conn.setRequestProperty("Content-Type", "application/octet-stream");
                    if (token != null && !token.isEmpty()) {
                        conn.setRequestProperty("X-VoPort-Token", token);
                    }
                    String cid = prefs.getString("voport_client_id", "");
                    if (cid == null || cid.isEmpty()) {
                        cid = "and_" + java.util.UUID.randomUUID().toString().replace("-", "").substring(0, 16);
                        prefs.edit().putString("voport_client_id", cid).apply();
                    }
                    conn.setRequestProperty("X-VoPort-Client-Id", cid);
                    try {
                        String modelName = android.os.Build.MODEL != null ? android.os.Build.MODEL : "Android";
                        conn.setRequestProperty("X-VoPort-Client-Name", java.net.URLEncoder.encode(modelName, "UTF-8").replace("+", "%20"));
                        conn.setRequestProperty("X-VoPort-Client-Version", java.net.URLEncoder.encode(getClientVersionLabel(), "UTF-8").replace("+", "%20"));
                    } catch (Exception ignored) {}
                    conn.setFixedLengthStreamingMode(pcm.length);
                    try (OutputStream os = conn.getOutputStream()) {
                        os.write(pcm);
                    }
                    int status = conn.getResponseCode();
                    boolean ok = status >= 200 && status < 300;
                    InputStream is = ok ? conn.getInputStream() : conn.getErrorStream();
                    String resp = readAll(is);
                    evalJs("window.onAudioUploadComplete && window.onAudioUploadComplete("
                        + ok + "," + status + "," + jsQuote(resp) + ",\"\");");
                } catch (Exception e) {
                    evalJs("window.onAudioUploadComplete && window.onAudioUploadComplete(false,0,\"\","
                        + jsQuote(e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName()) + ");");
                } finally {
                    if (conn != null) conn.disconnect();
                }
            });
        }
    }
}
