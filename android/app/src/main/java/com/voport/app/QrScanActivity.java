package com.voport.app;

import android.Manifest;
import android.animation.ValueAnimator;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ImageFormat;
import android.graphics.Insets;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PorterDuff;
import android.graphics.PorterDuffXfermode;
import android.graphics.RectF;
import android.graphics.SurfaceTexture;
import android.graphics.drawable.GradientDrawable;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.util.Size;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.Surface;
import android.view.TextureView;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.animation.LinearInterpolator;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.google.zxing.BarcodeFormat;
import com.google.zxing.BinaryBitmap;
import com.google.zxing.DecodeHintType;
import com.google.zxing.MultiFormatReader;
import com.google.zxing.NotFoundException;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.Result;
import com.google.zxing.common.GlobalHistogramBinarizer;
import com.google.zxing.common.HybridBinarizer;

import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.Collections;
import java.util.EnumMap;
import java.util.Map;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

public class QrScanActivity extends Activity {
    public static final String EXTRA_QR_TEXT = "qr_text";
    public static final String EXTRA_QR_ERROR = "qr_error";

    private TextureView textureView;
    private ViewfinderOverlayView overlayView;
    private LinearLayout topBar;
    private LinearLayout bottomControls;
    private TextView torchButton;
    private TextView torchLabel;

    private CameraDevice cameraDevice;
    private CameraCaptureSession captureSession;
    private CaptureRequest.Builder previewRequestBuilder;
    private ImageReader imageReader;
    private String cameraId;
    private Size previewSize = new Size(1280, 720);
    private Size analysisSize = new Size(1280, 720);
    private int sensorOrientation = 90;
    private boolean flashAvailable = false;
    private boolean torchEnabled = false;
    private int afMode = CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE;

    private HandlerThread cameraThread;
    private Handler cameraHandler;
    private HandlerThread decodeThread;
    private Handler decodeHandler;

    private final Semaphore cameraLock = new Semaphore(1);
    private final AtomicBoolean decoded = new AtomicBoolean(false);
    private final AtomicBoolean decodingFrame = new AtomicBoolean(false);
    private int frameCounter = 0;

    private MultiFormatReader qrReader;
    private byte[] reusableYBuffer;
    private byte[] reusableRowBuffer;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            finishWithError("未授予相机权限");
            return;
        }

        Window win = getWindow();
        win.setStatusBarColor(Color.TRANSPARENT);
        win.setNavigationBarColor(Color.TRANSPARENT);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            win.setDecorFitsSystemWindows(false);
        }

        initQrReader();
        buildUi();
        applyDarkSystemBars();
    }

    private void initQrReader() {
        qrReader = new MultiFormatReader();
        Map<DecodeHintType, Object> hints = new EnumMap<>(DecodeHintType.class);
        hints.put(DecodeHintType.POSSIBLE_FORMATS, Collections.singletonList(BarcodeFormat.QR_CODE));
        hints.put(DecodeHintType.TRY_HARDER, Boolean.TRUE);
        hints.put(DecodeHintType.CHARACTER_SET, "UTF-8");
        qrReader.setHints(hints);
    }

    private void applyDarkSystemBars() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            WindowInsetsController ctrl = getWindow().getInsetsController();
            if (ctrl != null) {
                int mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                ctrl.setSystemBarsAppearance(0, mask);
            }
        }
    }

    private int dp(float v) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics()));
    }

    private void buildUi() {
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);

        textureView = new TextureView(this);
        textureView.setLayoutParams(new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT
        ));
        root.addView(textureView);

        overlayView = new ViewfinderOverlayView(this);
        overlayView.setLayoutParams(new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT
        ));
        root.addView(overlayView);

        // Top bar with close button and title
        topBar = new LinearLayout(this);
        topBar.setOrientation(LinearLayout.HORIZONTAL);
        topBar.setGravity(Gravity.CENTER_VERTICAL);
        topBar.setPadding(dp(16), dp(42), dp(16), dp(12));
        FrameLayout.LayoutParams topLp = new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
            Gravity.TOP
        );
        topBar.setLayoutParams(topLp);

        TextView closeBtn = new TextView(this);
        closeBtn.setText("\u2715");
        closeBtn.setTextColor(Color.WHITE);
        closeBtn.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
        closeBtn.setGravity(Gravity.CENTER);
        closeBtn.setContentDescription("关闭扫码");
        GradientDrawable closeBg = new GradientDrawable();
        closeBg.setShape(GradientDrawable.OVAL);
        closeBg.setColor(Color.parseColor("#66000000"));
        closeBg.setStroke(dp(1), Color.parseColor("#38FFFFFF"));
        closeBtn.setBackground(closeBg);
        LinearLayout.LayoutParams closeLp = new LinearLayout.LayoutParams(dp(42), dp(42));
        closeBtn.setLayoutParams(closeLp);
        closeBtn.setOnClickListener(v -> {
            setResult(RESULT_CANCELED);
            finish();
        });
        topBar.addView(closeBtn);

        TextView titleView = new TextView(this);
        titleView.setText("扫码配对电脑");
        titleView.setTextColor(Color.WHITE);
        titleView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        titleView.setGravity(Gravity.CENTER);
        titleView.setShadowLayer(4f, 0f, 1f, Color.parseColor("#88000000"));
        LinearLayout.LayoutParams titleLp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        titleLp.setMargins(0, 0, dp(42), 0);
        titleView.setLayoutParams(titleLp);
        topBar.addView(titleView);

        root.addView(topBar);

        // Bottom controls: hint text + flashlight button
        bottomControls = new LinearLayout(this);
        bottomControls.setOrientation(LinearLayout.VERTICAL);
        bottomControls.setGravity(Gravity.CENTER_HORIZONTAL);
        bottomControls.setPadding(dp(24), dp(12), dp(24), dp(44));
        FrameLayout.LayoutParams bottomLp = new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT,
            Gravity.BOTTOM
        );
        bottomControls.setLayoutParams(bottomLp);

        TextView hintText = new TextView(this);
        hintText.setText("扫描电脑端 VoPort 配对二维码");
        hintText.setTextColor(Color.WHITE);
        hintText.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        hintText.setGravity(Gravity.CENTER);
        hintText.setShadowLayer(4f, 0f, 1f, Color.parseColor("#99000000"));
        bottomControls.addView(hintText);

        TextView subHint = new TextView(this);
        subHint.setText("自动识别局域网与 Tailscale 地址并建立连接");
        subHint.setTextColor(Color.parseColor("#CCFFFFFF"));
        subHint.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        subHint.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ViewGroup.LayoutParams.WRAP_CONTENT
        );
        subLp.topMargin = dp(6);
        subLp.bottomMargin = dp(24);
        subHint.setLayoutParams(subLp);
        bottomControls.addView(subHint);

        torchButton = new TextView(this);
        torchButton.setText("\u26A1");
        torchButton.setTextColor(Color.WHITE);
        torchButton.setTextSize(TypedValue.COMPLEX_UNIT_SP, 22);
        torchButton.setGravity(Gravity.CENTER);
        torchButton.setContentDescription("开关手电筒");
        LinearLayout.LayoutParams torchLp = new LinearLayout.LayoutParams(dp(56), dp(56));
        torchButton.setLayoutParams(torchLp);
        torchButton.setOnClickListener(v -> toggleTorch());
        bottomControls.addView(torchButton);

        torchLabel = new TextView(this);
        torchLabel.setText("手电筒");
        torchLabel.setTextColor(Color.parseColor("#DDFFFFFF"));
        torchLabel.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        torchLabel.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams torchLblLp = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT,
            ViewGroup.LayoutParams.WRAP_CONTENT
        );
        torchLblLp.topMargin = dp(8);
        torchLabel.setLayoutParams(torchLblLp);
        bottomControls.addView(torchLabel);

        updateTorchUi();
        root.addView(bottomControls);

        root.setOnApplyWindowInsetsListener((v, insets) -> {
            int topInset = dp(32);
            int bottomInset = dp(20);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                Insets top = insets.getInsets(WindowInsets.Type.statusBars() | WindowInsets.Type.displayCutout());
                Insets nav = insets.getInsets(WindowInsets.Type.navigationBars());
                topInset = top.top;
                bottomInset = nav.bottom;
            } else {
                topInset = insets.getSystemWindowInsetTop();
                bottomInset = insets.getSystemWindowInsetBottom();
            }
            topBar.setPadding(dp(16), topInset + dp(12), dp(16), dp(12));
            bottomControls.setPadding(dp(24), dp(12), dp(24), bottomInset + dp(28));
            return insets;
        });

        setContentView(root);
    }

    private void updateTorchUi() {
        if (torchButton == null || torchLabel == null) return;
        GradientDrawable bg = new GradientDrawable();
        bg.setShape(GradientDrawable.OVAL);
        if (torchEnabled) {
            bg.setColor(Color.parseColor("#F59E0B"));
            bg.setStroke(dp(1), Color.parseColor("#FFFDE68A"));
            torchButton.setTextColor(Color.parseColor("#111827"));
            torchLabel.setText("关闭手电筒");
        } else {
            bg.setColor(Color.parseColor("#66000000"));
            bg.setStroke(dp(1), Color.parseColor("#44FFFFFF"));
            torchButton.setTextColor(Color.WHITE);
            torchLabel.setText("手电筒");
        }
        torchButton.setBackground(bg);
    }

    private void toggleTorch() {
        if (!flashAvailable || captureSession == null || previewRequestBuilder == null) {
            return;
        }
        torchEnabled = !torchEnabled;
        updateTorchUi();
        if (cameraHandler != null) {
            cameraHandler.post(() -> {
                try {
                    if (captureSession != null && previewRequestBuilder != null) {
                        previewRequestBuilder.set(
                            CaptureRequest.FLASH_MODE,
                            torchEnabled ? CaptureRequest.FLASH_MODE_TORCH : CaptureRequest.FLASH_MODE_OFF
                        );
                        captureSession.setRepeatingRequest(previewRequestBuilder.build(), null, cameraHandler);
                    }
                } catch (Exception ignored) {}
            });
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (decoded.get()) return;
        startBackgroundThreads();
        if (overlayView != null) overlayView.startAnimation();
        if (textureView.isAvailable()) {
            openCamera(textureView.getWidth(), textureView.getHeight());
        } else {
            textureView.setSurfaceTextureListener(surfaceTextureListener);
        }
    }

    @Override
    protected void onPause() {
        if (overlayView != null) overlayView.stopAnimation();
        closeCamera();
        stopBackgroundThreads();
        super.onPause();
    }

    private void startBackgroundThreads() {
        cameraThread = new HandlerThread("QrCameraThread");
        cameraThread.start();
        cameraHandler = new Handler(cameraThread.getLooper());

        decodeThread = new HandlerThread("QrDecodeThread");
        decodeThread.start();
        decodeHandler = new Handler(decodeThread.getLooper());
    }

    private void stopBackgroundThreads() {
        if (cameraThread != null) {
            cameraThread.quitSafely();
            try { cameraThread.join(1000); } catch (InterruptedException ignored) {}
            cameraThread = null;
            cameraHandler = null;
        }
        if (decodeThread != null) {
            decodeThread.quitSafely();
            try { decodeThread.join(1000); } catch (InterruptedException ignored) {}
            decodeThread = null;
            decodeHandler = null;
        }
    }

    private final TextureView.SurfaceTextureListener surfaceTextureListener = new TextureView.SurfaceTextureListener() {
        @Override
        public void onSurfaceTextureAvailable(SurfaceTexture surface, int width, int height) {
            openCamera(width, height);
        }

        @Override
        public void onSurfaceTextureSizeChanged(SurfaceTexture surface, int width, int height) {
            configureTransform(width, height);
        }

        @Override
        public boolean onSurfaceTextureDestroyed(SurfaceTexture surface) {
            return true;
        }

        @Override
        public void onSurfaceTextureUpdated(SurfaceTexture surface) {}
    };

    private void selectCamera(CameraManager manager) throws CameraAccessException {
        String fallbackId = null;
        for (String id : manager.getCameraIdList()) {
            CameraCharacteristics chars = manager.getCameraCharacteristics(id);
            Integer facing = chars.get(CameraCharacteristics.LENS_FACING);
            if (fallbackId == null) fallbackId = id;
            if (facing != null && facing == CameraCharacteristics.LENS_FACING_BACK) {
                cameraId = id;
                break;
            }
        }
        if (cameraId == null) cameraId = fallbackId;
        if (cameraId == null) {
            throw new CameraAccessException(CameraAccessException.CAMERA_DISCONNECTED, "未检测到可用摄像头");
        }

        CameraCharacteristics chars = manager.getCameraCharacteristics(cameraId);
        Integer orient = chars.get(CameraCharacteristics.SENSOR_ORIENTATION);
        sensorOrientation = orient != null ? orient : 90;

        Boolean hasFlash = chars.get(CameraCharacteristics.FLASH_INFO_AVAILABLE);
        flashAvailable = Boolean.TRUE.equals(hasFlash);
        runOnUiThread(() -> {
            int vis = flashAvailable ? View.VISIBLE : View.GONE;
            if (torchButton != null) torchButton.setVisibility(vis);
            if (torchLabel != null) torchLabel.setVisibility(vis);
        });

        afMode = CaptureRequest.CONTROL_AF_MODE_OFF;
        int[] afModes = chars.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES);
        if (afModes != null) {
            for (int m : afModes) {
                if (m == CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE) {
                    afMode = CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE;
                    break;
                }
                if (m == CaptureRequest.CONTROL_AF_MODE_AUTO) {
                    afMode = CaptureRequest.CONTROL_AF_MODE_AUTO;
                }
            }
        }

        StreamConfigurationMap map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        if (map != null) {
            Size[] previewSizes = map.getOutputSizes(SurfaceTexture.class);
            if (previewSizes != null && previewSizes.length > 0) {
                previewSize = chooseBestSize(previewSizes, 1920, 1080);
            }
            Size[] yuvSizes = map.getOutputSizes(ImageFormat.YUV_420_888);
            if (yuvSizes != null && yuvSizes.length > 0) {
                analysisSize = chooseBestSize(yuvSizes, 1280, 720);
            }
        }
    }

    private static Size chooseBestSize(Size[] choices, int maxW, int maxH) {
        Size best = choices[0];
        long bestArea = 0;
        for (Size s : choices) {
            int w = s.getWidth();
            int h = s.getHeight();
            if (w <= maxW && h <= maxH && w >= 640 && h >= 480) {
                long area = (long) w * h;
                if (area > bestArea) {
                    bestArea = area;
                    best = s;
                }
            }
        }
        if (bestArea > 0) return best;
        // Fallback: smallest size >= 640x480
        Size smallest = choices[0];
        long smallestArea = Long.MAX_VALUE;
        for (Size s : choices) {
            long area = (long) s.getWidth() * s.getHeight();
            if (area >= 640L * 480L && area < smallestArea) {
                smallestArea = area;
                smallest = s;
            }
        }
        return smallest;
    }

    private void configureTransform(int viewWidth, int viewHeight) {
        if (textureView == null || previewSize == null || viewWidth <= 0 || viewHeight <= 0) return;
        boolean swapped = (sensorOrientation == 90 || sensorOrientation == 270);
        float bufW = swapped ? previewSize.getHeight() : previewSize.getWidth();
        float bufH = swapped ? previewSize.getWidth() : previewSize.getHeight();
        float viewRatio = (float) viewWidth / (float) viewHeight;
        float bufRatio = bufW / bufH;

        float scaleX = 1f;
        float scaleY = 1f;
        if (bufRatio > viewRatio) {
            scaleX = bufRatio / viewRatio;
        } else {
            scaleY = viewRatio / bufRatio;
        }
        Matrix matrix = new Matrix();
        matrix.setScale(scaleX, scaleY, viewWidth / 2f, viewHeight / 2f);
        textureView.setTransform(matrix);
    }

    private void openCamera(int viewWidth, int viewHeight) {
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            finishWithError("未授予相机权限");
            return;
        }
        CameraManager manager = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
        if (manager == null) {
            finishWithError("无法访问系统相机服务");
            return;
        }
        try {
            selectCamera(manager);
            runOnUiThread(() -> configureTransform(viewWidth, viewHeight));

            imageReader = ImageReader.newInstance(
                analysisSize.getWidth(),
                analysisSize.getHeight(),
                ImageFormat.YUV_420_888,
                2
            );
            imageReader.setOnImageAvailableListener(onImageAvailableListener, decodeHandler);

            if (!cameraLock.tryAcquire(2500, TimeUnit.MILLISECONDS)) {
                finishWithError("相机初始化超时");
                return;
            }
            manager.openCamera(cameraId, stateCallback, cameraHandler);
        } catch (Exception e) {
            cameraLock.release();
            finishWithError("无法打开相机：" + (e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName()));
        }
    }

    private void closeCamera() {
        try {
            cameraLock.acquire();
            torchEnabled = false;
            if (captureSession != null) {
                try { captureSession.close(); } catch (Exception ignored) {}
                captureSession = null;
            }
            if (cameraDevice != null) {
                try { cameraDevice.close(); } catch (Exception ignored) {}
                cameraDevice = null;
            }
            if (imageReader != null) {
                try { imageReader.close(); } catch (Exception ignored) {}
                imageReader = null;
            }
        } catch (InterruptedException ignored) {
        } finally {
            cameraLock.release();
        }
    }

    private final CameraDevice.StateCallback stateCallback = new CameraDevice.StateCallback() {
        @Override
        public void onOpened(CameraDevice camera) {
            cameraLock.release();
            cameraDevice = camera;
            createPreviewSession();
        }

        @Override
        public void onDisconnected(CameraDevice camera) {
            cameraLock.release();
            camera.close();
            cameraDevice = null;
        }

        @Override
        public void onError(CameraDevice camera, int error) {
            cameraLock.release();
            camera.close();
            cameraDevice = null;
            finishWithError("相机打开失败（错误码 " + error + "）");
        }
    };

    @SuppressWarnings("deprecation")
    private void createPreviewSession() {
        try {
            SurfaceTexture texture = textureView.getSurfaceTexture();
            if (texture == null || cameraDevice == null || imageReader == null) return;

            texture.setDefaultBufferSize(previewSize.getWidth(), previewSize.getHeight());
            Surface previewSurface = new Surface(texture);
            Surface analysisSurface = imageReader.getSurface();

            previewRequestBuilder = cameraDevice.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
            previewRequestBuilder.addTarget(previewSurface);
            previewRequestBuilder.addTarget(analysisSurface);

            cameraDevice.createCaptureSession(
                Arrays.asList(previewSurface, analysisSurface),
                new CameraCaptureSession.StateCallback() {
                    @Override
                    public void onConfigured(CameraCaptureSession session) {
                        if (cameraDevice == null) return;
                        captureSession = session;
                        try {
                            previewRequestBuilder.set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO);
                            if (afMode != CaptureRequest.CONTROL_AF_MODE_OFF) {
                                previewRequestBuilder.set(CaptureRequest.CONTROL_AF_MODE, afMode);
                            }
                            previewRequestBuilder.set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON);
                            if (flashAvailable && torchEnabled) {
                                previewRequestBuilder.set(CaptureRequest.FLASH_MODE, CaptureRequest.FLASH_MODE_TORCH);
                            }
                            captureSession.setRepeatingRequest(previewRequestBuilder.build(), null, cameraHandler);
                        } catch (Exception e) {
                            finishWithError("相机预览启动失败");
                        }
                    }

                    @Override
                    public void onConfigureFailed(CameraCaptureSession session) {
                        finishWithError("相机预览配置失败");
                    }
                },
                cameraHandler
            );
        } catch (Exception e) {
            finishWithError("无法创建相机预览会话");
        }
    }

    private final ImageReader.OnImageAvailableListener onImageAvailableListener = reader -> {
        Image image = null;
        try {
            image = reader.acquireLatestImage();
            if (image == null || decoded.get()) return;
            if (!decodingFrame.compareAndSet(false, true)) return;
            try {
                decodeYuvImage(image);
            } finally {
                decodingFrame.set(false);
            }
        } catch (Exception ignored) {
        } finally {
            if (image != null) {
                try { image.close(); } catch (Exception ignored) {}
            }
        }
    };

    private void decodeYuvImage(Image image) {
        int width = image.getWidth();
        int height = image.getHeight();
        if (width <= 0 || height <= 0) return;

        Image.Plane yPlane = image.getPlanes()[0];
        ByteBuffer yBuf = yPlane.getBuffer();
        int rowStride = yPlane.getRowStride();
        int pixelStride = yPlane.getPixelStride();

        int ySize = width * height;
        if (reusableYBuffer == null || reusableYBuffer.length != ySize) {
            reusableYBuffer = new byte[ySize];
        }

        if (pixelStride == 1 && rowStride == width && yBuf.remaining() >= ySize) {
            yBuf.get(reusableYBuffer, 0, ySize);
        } else {
            if (reusableRowBuffer == null || reusableRowBuffer.length < rowStride) {
                reusableRowBuffer = new byte[rowStride];
            }
            for (int row = 0; row < height; row++) {
                int remaining = yBuf.remaining();
                if (remaining <= 0) break;
                int toRead = Math.min(rowStride, remaining);
                yBuf.get(reusableRowBuffer, 0, toRead);
                int dstOffset = row * width;
                if (pixelStride == 1) {
                    System.arraycopy(reusableRowBuffer, 0, reusableYBuffer, dstOffset, Math.min(width, toRead));
                } else {
                    for (int col = 0; col < width && col * pixelStride < toRead; col++) {
                        reusableYBuffer[dstOffset + col] = reusableRowBuffer[col * pixelStride];
                    }
                }
            }
        }

        frameCounter++;
        int cropSize = Math.round(Math.min(width, height) * 0.78f);
        int left = Math.max(0, (width - cropSize) / 2);
        int top = Math.max(0, (height - cropSize) / 2);

        // 1. Fast center square crop with HybridBinarizer
        PlanarYUVLuminanceSource cropSource = new PlanarYUVLuminanceSource(
            reusableYBuffer, width, height, left, top, cropSize, cropSize, false
        );
        Result result = tryDecode(cropSource, false);

        // 2. Alternate frames: try full-frame or inverted luminance for dark-theme/high-glare screens
        if (result == null && (frameCounter % 2 == 0)) {
            result = tryDecode(cropSource, true);
        }
        if (result == null && (frameCounter % 3 == 0)) {
            PlanarYUVLuminanceSource fullSource = new PlanarYUVLuminanceSource(
                reusableYBuffer, width, height, 0, 0, width, height, false
            );
            result = tryDecode(fullSource, false);
        }

        if (result != null && result.getText() != null && !result.getText().isEmpty()) {
            onQrDecoded(result.getText());
        }
    }

    private Result tryDecode(PlanarYUVLuminanceSource source, boolean tryAlt) {
        try {
            if (!tryAlt) {
                return qrReader.decodeWithState(new BinaryBitmap(new HybridBinarizer(source)));
            }
            try {
                return qrReader.decodeWithState(new BinaryBitmap(new GlobalHistogramBinarizer(source)));
            } catch (NotFoundException ignored) {
                return qrReader.decodeWithState(new BinaryBitmap(new HybridBinarizer(source.invert())));
            }
        } catch (NotFoundException ignored) {
            return null;
        } catch (Exception ignored) {
            return null;
        } finally {
            qrReader.reset();
        }
    }

    private void onQrDecoded(String qrText) {
        if (!decoded.compareAndSet(false, true)) return;
        runOnUiThread(() -> {
            triggerSuccessHaptic();
            Intent data = new Intent();
            data.putExtra(EXTRA_QR_TEXT, qrText);
            setResult(RESULT_OK, data);
            finish();
        });
    }

    private void triggerSuccessHaptic() {
        try {
            if (overlayView != null) {
                int code = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R
                    ? HapticFeedbackConstants.CONFIRM
                    : HapticFeedbackConstants.LONG_PRESS;
                overlayView.performHapticFeedback(code);
            }
            Vibrator vib = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
            if (vib != null && vib.hasVibrator()) {
                vib.vibrate(VibrationEffect.createOneShot(45, VibrationEffect.DEFAULT_AMPLITUDE));
            }
        } catch (Exception ignored) {}
    }

    private void finishWithError(String msg) {
        runOnUiThread(() -> {
            if (isFinishing()) return;
            Intent data = new Intent();
            data.putExtra(EXTRA_QR_ERROR, msg);
            setResult(RESULT_CANCELED, data);
            finish();
        });
    }

    /**
     * Clean rounded viewfinder overlay with translucent scrim, corner accents, and subtle scan beam.
     */
    private static final class ViewfinderOverlayView extends View {
        private final Paint scrimPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint clearPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint borderPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint cornerPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint beamPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF frameRect = new RectF();
        private final Path cornerPath = new Path();
        private final float density;
        private float beamProgress = 0f;
        private ValueAnimator animator;

        ViewfinderOverlayView(Context context) {
            super(context);
            density = context.getResources().getDisplayMetrics().density;
            setLayerType(LAYER_TYPE_SOFTWARE, null);

            scrimPaint.setColor(Color.parseColor("#8C000000"));
            scrimPaint.setStyle(Paint.Style.FILL);

            clearPaint.setXfermode(new PorterDuffXfermode(PorterDuff.Mode.CLEAR));

            borderPaint.setColor(Color.parseColor("#55FFFFFF"));
            borderPaint.setStyle(Paint.Style.STROKE);
            borderPaint.setStrokeWidth(1.2f * density);

            cornerPaint.setColor(Color.parseColor("#2DD4BF"));
            cornerPaint.setStyle(Paint.Style.STROKE);
            cornerPaint.setStrokeWidth(3.5f * density);
            cornerPaint.setStrokeCap(Paint.Cap.ROUND);

            beamPaint.setColor(Color.parseColor("#CC2DD4BF"));
            beamPaint.setStyle(Paint.Style.STROKE);
            beamPaint.setStrokeWidth(2.2f * density);
            beamPaint.setStrokeCap(Paint.Cap.ROUND);
        }

        void startAnimation() {
            if (animator != null && animator.isRunning()) return;
            animator = ValueAnimator.ofFloat(0f, 1f);
            animator.setDuration(2000);
            animator.setRepeatCount(ValueAnimator.INFINITE);
            animator.setRepeatMode(ValueAnimator.REVERSE);
            animator.setInterpolator(new LinearInterpolator());
            animator.addUpdateListener(a -> {
                beamProgress = (float) a.getAnimatedValue();
                invalidate();
            });
            animator.start();
        }

        void stopAnimation() {
            if (animator != null) {
                animator.cancel();
                animator = null;
            }
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            int w = getWidth();
            int h = getHeight();
            if (w <= 0 || h <= 0) return;

            float boxSize = Math.min(w * 0.70f, 268f * density);
            float left = (w - boxSize) / 2f;
            float top = (h - boxSize) * 0.44f;
            float right = left + boxSize;
            float bottom = top + boxSize;
            float radius = 20f * density;
            frameRect.set(left, top, right, bottom);

            canvas.drawRect(0, 0, w, h, scrimPaint);
            canvas.drawRoundRect(frameRect, radius, radius, clearPaint);
            canvas.drawRoundRect(frameRect, radius, radius, borderPaint);

            // Precision corner arcs
            float len = 22f * density;
            cornerPath.reset();
            // Top-left
            cornerPath.moveTo(left, top + radius + len);
            cornerPath.lineTo(left, top + radius);
            cornerPath.quadTo(left, top, left + radius, top);
            cornerPath.lineTo(left + radius + len, top);
            // Top-right
            cornerPath.moveTo(right - radius - len, top);
            cornerPath.lineTo(right - radius, top);
            cornerPath.quadTo(right, top, right, top + radius);
            cornerPath.lineTo(right, top + radius + len);
            // Bottom-right
            cornerPath.moveTo(right, bottom - radius - len);
            cornerPath.lineTo(right, bottom - radius);
            cornerPath.quadTo(right, bottom, right - radius, bottom);
            cornerPath.lineTo(right - radius - len, bottom);
            // Bottom-left
            cornerPath.moveTo(left + radius + len, bottom);
            cornerPath.lineTo(left + radius, bottom);
            cornerPath.quadTo(left, bottom, left, bottom - radius);
            cornerPath.lineTo(left, bottom - radius - len);
            canvas.drawPath(cornerPath, cornerPaint);

            // Subtle scanning beam inside the frame
            float pad = 18f * density;
            float y = (top + pad) + beamProgress * (boxSize - 2f * pad);
            canvas.drawLine(left + pad, y, right - pad, y, beamPaint);
        }
    }
}
