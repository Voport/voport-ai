package com.voport.app;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import android.os.Build;
import android.os.VibrationEffect;
import android.os.Vibrator;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Pure-Java PCM synthesizer for VoPort task status notifications.
 * Uses Android AudioTrack (USAGE_MEDIA + CONTENT_TYPE_SONIFICATION) so desk
 * alerts play reliably even after hours of hands-free desk display use.
 *
 * Includes 3 distinct selectable packs:
 *   1. "arcade"  — Faithful port of AgentPager's 8-bit square/triangle synthesizer
 *   2. "zen"     — Warm harmonic glass-bell / marimba chords for quiet desks
 *   3. "cockpit" — Crisp futuristic telemetry triangle/chirp synth
 */
public final class DeskSoundEngine {
    public static final int DEFAULT_SAMPLE_RATE = 48_000;

    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private final AudioManager audioManager;
    private final Vibrator vibrator;
    private final AudioAttributes audioAttributes;
    private final AudioFocusRequest focusRequest;

    @FunctionalInterface
    private interface Waveform {
        double sample(double elapsedSec, double durationSec);
    }

    public DeskSoundEngine(Context context) {
        this.audioManager = (AudioManager) context.getSystemService(Context.AUDIO_SERVICE);
        this.vibrator = (Vibrator) context.getSystemService(Context.VIBRATOR_SERVICE);
        this.audioAttributes = new AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_MEDIA)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
            .build();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            this.focusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                .setAudioAttributes(audioAttributes)
                .setOnAudioFocusChangeListener(change -> {})
                .build();
        } else {
            this.focusRequest = null;
        }
    }

    public void play(String pack, String cue) {
        play(pack, cue, true);
    }

    public void play(String pack, String cue, boolean allowVibrate) {
        final String safePack = (pack == null || pack.isEmpty()) ? "arcade" : pack.trim().toLowerCase();
        final String safeCue = (cue == null || cue.isEmpty()) ? "task_complete" : cue.trim().toLowerCase();
        executor.execute(() -> {
            try {
                playSync(safePack, safeCue);
            } catch (Exception ignored) {
            }
        });
        if (allowVibrate && "input_required".equals(safeCue) && vibrator != null) {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    vibrator.vibrate(VibrationEffect.createOneShot(70, 110));
                } else {
                    vibrator.vibrate(70);
                }
            } catch (Exception ignored) {
            }
        }
    }

    public void close() {
        executor.shutdownNow();
    }

    private void playSync(String pack, String cue) {
        int sr = AudioTrack.getNativeOutputSampleRate(AudioManager.STREAM_MUSIC);
        if (sr < 8_000) sr = DEFAULT_SAMPLE_RATE;

        short[] pcm = render(pack, cue, sr);
        int minBuf = AudioTrack.getMinBufferSize(
            sr, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT
        );
        int bufBytes = Math.max(pcm.length * 2, Math.max(minBuf, 2048));

        AudioTrack track = new AudioTrack.Builder()
            .setAudioAttributes(audioAttributes)
            .setAudioFormat(
                new AudioFormat.Builder()
                    .setSampleRate(sr)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build()
            )
            .setTransferMode(AudioTrack.MODE_STATIC)
            .setBufferSizeInBytes(bufBytes)
            .build();

        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && audioManager != null && focusRequest != null) {
                audioManager.requestAudioFocus(focusRequest);
            }
            int written = track.write(pcm, 0, pcm.length);
            if (written <= 0 || track.getState() != AudioTrack.STATE_INITIALIZED) {
                return;
            }
            track.setVolume(1.0f);
            track.play();
            long sleepMs = (pcm.length * 1000L / sr) + 45L;
            Thread.sleep(sleepMs);
        } catch (InterruptedException ignored) {
            Thread.currentThread().interrupt();
        } finally {
            try { track.stop(); } catch (Exception ignored) {}
            try { track.release(); } catch (Exception ignored) {}
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && audioManager != null && focusRequest != null) {
                try { audioManager.abandonAudioFocusRequest(focusRequest); } catch (Exception ignored) {}
            }
        }
    }

    private static short[] render(String pack, String cue, int sr) {
        float[] buf;
        float gain;
        if ("zen".equals(pack)) {
            buf = renderZen(cue, sr);
            gain = 1.25f;
        } else if ("cockpit".equals(pack)) {
            buf = renderCockpit(cue, sr);
            gain = 1.35f;
        } else {
            buf = renderArcade(cue, sr);
            gain = 1.5f;
        }
        short[] out = new short[buf.length];
        for (int i = 0; i < buf.length; i++) {
            float v = buf[i] * gain;
            if (v > 1.0f) v = 1.0f;
            if (v < -1.0f) v = -1.0f;
            out[i] = (short) (v * Short.MAX_VALUE);
        }
        return out;
    }

    /* ==================== PACK 1: ARCADE (AgentPager Original) ==================== */
    private static float[] renderArcade(String cue, int sr) {
        switch (cue) {
            case "task_acknowledge": {
                float[] out = new float[samples(0.22, sr)];
                addPulse(out, sr, 987.76, 0.0, 0.055, 0.20, 0.004, 0.008, 0.5);
                addPulse(out, sr, 1318.51, 0.06, 0.12, 0.24, 0.008, 0.018, 0.5);
                return out;
            }
            case "input_required": {
                float[] out = new float[samples(0.60, sr)];
                addPulse(out, sr, 523.25, 0.0, 0.10, 0.20, 0.005, 0.02, 0.5);
                addPulse(out, sr, 698.46, 0.10, 0.10, 0.22, 0.005, 0.02, 0.5);
                addPulse(out, sr, 698.46, 0.28, 0.10, 0.20, 0.005, 0.02, 0.5);
                addPulse(out, sr, 880.00, 0.38, 0.16, 0.21, 0.005, 0.03, 0.5);
                addTriangle(out, sr, 174.61, 0.0, 0.50, 0.05, 0.005, 0.10);
                return out;
            }
            case "task_interrupted": {
                float[] out = new float[samples(0.50, sr)];
                double[] freqs = {261.63, 220.0, 174.61};
                for (int i = 0; i < freqs.length; i++) {
                    double start = i * 0.13;
                    addPulse(out, sr, freqs[i], start, 0.12, 0.20, 0.005, 0.015, 0.5);
                    addPulse(out, sr, freqs[i] * 1.015, start, 0.12, 0.12, 0.005, 0.015, 0.5);
                }
                addTriangle(out, sr, 87.305, 0.0, 0.40, 0.06, 0.005, 0.10);
                return out;
            }
            case "task_complete":
            default: {
                float[] out = new float[samples(1.10, sr)];
                addPulse(out, sr, 659.25, 0.0, 0.07, 0.20, 0.005, 0.02, 0.5);
                addPulse(out, sr, 783.99, 0.08, 0.07, 0.20, 0.005, 0.02, 0.5);
                addPulse(out, sr, 1046.50, 0.16, 0.55, 0.22, 0.005, 0.25, 0.5);
                addTriangle(out, sr, 523.25, 0.16, 0.55, 0.10, 0.005, 0.20);
                addTriangle(out, sr, 1046.50, 0.50, 0.50, 0.04, 0.005, 0.20);
                return out;
            }
        }
    }

    /* ==================== PACK 2: ZEN GLASS (Minimalist Acoustic Bell) ==================== */
    private static float[] renderZen(String cue, int sr) {
        switch (cue) {
            case "task_acknowledge": {
                float[] out = new float[samples(0.42, sr)];
                addBell(out, sr, 587.33, 0.0, 0.24, 0.26, 7.5);
                addBell(out, sr, 880.00, 0.08, 0.30, 0.28, 6.5);
                return out;
            }
            case "input_required": {
                float[] out = new float[samples(0.76, sr)];
                addBell(out, sr, 659.25, 0.0, 0.34, 0.26, 6.0);
                addBell(out, sr, 987.77, 0.16, 0.38, 0.26, 5.5);
                addBell(out, sr, 659.25, 0.36, 0.36, 0.22, 5.8);
                addBell(out, sr, 1318.51, 0.44, 0.30, 0.18, 6.5);
                return out;
            }
            case "task_interrupted": {
                float[] out = new float[samples(0.56, sr)];
                addBell(out, sr, 392.00, 0.0, 0.26, 0.28, 8.0);
                addBell(out, sr, 311.13, 0.15, 0.36, 0.28, 6.5);
                return out;
            }
            case "task_complete":
            default: {
                float[] out = new float[samples(1.15, sr)];
                addBell(out, sr, 523.25, 0.0, 0.65, 0.22, 4.5);
                addBell(out, sr, 659.25, 0.09, 0.68, 0.22, 4.4);
                addBell(out, sr, 783.99, 0.18, 0.72, 0.24, 4.2);
                addBell(out, sr, 1174.66, 0.28, 0.80, 0.20, 3.8);
                return out;
            }
        }
    }

    /* ==================== PACK 3: SYNTH COCKPIT (Telemetry HUD) ==================== */
    private static float[] renderCockpit(String cue, int sr) {
        switch (cue) {
            case "task_acknowledge": {
                float[] out = new float[samples(0.24, sr)];
                addChirp(out, sr, 720.0, 1080.0, 0.0, 0.075, 0.26);
                addTriangle(out, sr, 1440.0, 0.09, 0.09, 0.22, 0.004, 0.035);
                return out;
            }
            case "input_required": {
                float[] out = new float[samples(0.60, sr)];
                addChirp(out, sr, 660.0, 880.0, 0.0, 0.11, 0.26);
                addTriangle(out, sr, 1174.66, 0.12, 0.11, 0.24, 0.004, 0.04);
                addChirp(out, sr, 660.0, 880.0, 0.30, 0.11, 0.26);
                addTriangle(out, sr, 1318.51, 0.42, 0.14, 0.24, 0.004, 0.05);
                return out;
            }
            case "task_interrupted": {
                float[] out = new float[samples(0.46, sr)];
                addChirp(out, sr, 460.0, 165.0, 0.0, 0.26, 0.30);
                addTriangle(out, sr, 155.56, 0.24, 0.18, 0.24, 0.005, 0.07);
                return out;
            }
            case "task_complete":
            default: {
                float[] out = new float[samples(0.88, sr)];
                addTriangle(out, sr, 523.25, 0.0, 0.11, 0.24, 0.005, 0.03);
                addTriangle(out, sr, 783.99, 0.08, 0.12, 0.24, 0.005, 0.03);
                addChirp(out, sr, 1046.50, 1567.98, 0.16, 0.16, 0.22);
                addBell(out, sr, 1046.50, 0.20, 0.62, 0.20, 4.8);
                return out;
            }
        }
    }

    private static void addPulse(
        float[] out, int sr, double freq, double startSec, double durSec,
        double amp, double atkSec, double relSec, double duty
    ) {
        addWave(out, sr, startSec, durSec, amp, atkSec, relSec, (t, d) -> {
            double ph = (t * freq) % 1.0;
            return ph < duty ? 1.0 : -1.0;
        });
    }

    private static void addTriangle(
        float[] out, int sr, double freq, double startSec, double durSec,
        double amp, double atkSec, double relSec
    ) {
        addWave(out, sr, startSec, durSec, amp, atkSec, relSec, (t, d) -> {
            double ph = (t * freq) % 1.0;
            return 2.0 * Math.abs(2.0 * ph - 1.0) - 1.0;
        });
    }

    private static void addBell(
        float[] out, int sr, double freq, double startSec, double durSec, double amp, double decayRate
    ) {
        addWave(out, sr, startSec, durSec, amp, 0.004, 0.03, (t, d) -> {
            double env = Math.exp(-decayRate * t);
            double s1 = Math.sin(2.0 * Math.PI * freq * t);
            double s2 = 0.28 * Math.sin(2.0 * Math.PI * freq * 2.0 * t) * Math.exp(-decayRate * 0.7 * t);
            double s3 = 0.09 * Math.sin(2.0 * Math.PI * freq * 3.01 * t) * Math.exp(-decayRate * 1.4 * t);
            return (s1 + s2 + s3) * env;
        });
    }

    private static void addChirp(
        float[] out, int sr, double f0, double f1, double startSec, double durSec, double amp
    ) {
        addWave(out, sr, startSec, durSec, amp, 0.004, 0.02, (t, d) -> {
            double k = (f1 - f0) / Math.max(0.001, d);
            double phase = 2.0 * Math.PI * (f0 * t + 0.5 * k * t * t);
            double s = Math.sin(phase);
            double tri = 2.0 * Math.abs(2.0 * (((f0 * t + 0.5 * k * t * t)) % 1.0) - 1.0) - 1.0;
            return 0.65 * s + 0.35 * tri;
        });
    }

    private static void addWave(
        float[] out, int sr, double startSec, double durSec,
        double amp, double atkSec, double relSec, Waveform wf
    ) {
        int start = samples(startSec, sr);
        int dur = samples(durSec, sr);
        for (int i = 0; i < dur; i++) {
            int idx = start + i;
            if (idx >= out.length) return;
            double t = (double) i / sr;
            double atk = atkSec <= 0.0 ? 1.0 : Math.min(1.0, Math.max(0.0, t / atkSec));
            double rem = (double) (dur - i) / sr;
            double rel = relSec <= 0.0 ? 1.0 : Math.min(1.0, Math.max(0.0, rem / relSec));
            out[idx] += (float) (wf.sample(t, durSec) * amp * Math.min(atk, rel));
        }
    }

    private static int samples(double sec, int sr) {
        return Math.max(1, (int) (sec * sr));
    }
}
