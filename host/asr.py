"""Local offline speech-to-text with Silero VAD, long-audio chunking, and hotword post-processing."""
import json, os, re, subprocess, sys, tempfile, threading, time, wave
from pathlib import Path

SENSE_VOICE_DIR_NAME = 'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17'
SILERO_VAD_FILENAME = 'silero_vad.onnx'
SPECIAL_TAG_RE = re.compile(r'<\|[^|]*\|>')
BLANK_RESULTS = {'', '[BLANK_AUDIO]', '[沉默]', '[静音]'}
ASCII_WORD_RE = re.compile(r'^[A-Za-z0-9_\-\s]+$')
END_PUNCT = set('。！？.!?；;，,、：:')


def clean_transcript(text, raise_on_empty=True):
    cleaned = SPECIAL_TAG_RE.sub('', text or '').strip()
    if not cleaned or cleaned in BLANK_RESULTS:
        if raise_on_empty:
            raise RuntimeError('没有检测到有效语音')
        return ''
    return cleaned


def join_segments(parts):
    out = ''
    for raw in parts:
        piece = (raw or '').strip()
        if not piece:
            continue
        if not out:
            out = piece
            continue
        prev_ch = out[-1]
        next_ch = piece[0]
        if prev_ch in END_PUNCT:
            if prev_ch in '.!?,;:' and next_ch.isascii() and next_ch.isalnum():
                out += ' ' + piece
            else:
                out += piece
        elif prev_ch.isascii() and prev_ch.isalnum() and next_ch.isascii() and next_ch.isalnum():
            out += ' ' + piece
        else:
            out += '，' + piece
    return out


class HotwordProcessor:
    """Auto-reloading hotword & regex replacement post-processor."""

    def __init__(self, config_path=None):
        self.config_path = Path(config_path) if config_path else None
        self._lock = threading.Lock()
        self._mtime = None
        self._compiled_regex = []
        self._compiled_terms = []

    def _compile(self, data):
        regex_rules = []
        for item in data.get('regex_rules') or []:
            pat = item.get('pattern')
            rep = item.get('replacement')
            if isinstance(pat, str) and isinstance(rep, str) and pat:
                regex_rules.append((re.compile(pat), rep))

        replacements = data.get('replacements') or {}
        term_rules = []
        # Match longer keys first so multi-word phrases win over single words.
        for src in sorted(replacements.keys(), key=len, reverse=True):
            dst = replacements[src]
            if not isinstance(src, str) or not isinstance(dst, str) or not src:
                continue
            if ASCII_WORD_RE.match(src):
                # Use ASCII lookarounds instead of \b so Chinese chars adjacent to English still match.
                pat = re.compile(r'(?i)(?<![A-Za-z0-9_])' + re.escape(src) + r'(?![A-Za-z0-9_])')
            else:
                pat = re.compile(re.escape(src))
            term_rules.append((pat, dst))

        self._compiled_regex = regex_rules
        self._compiled_terms = term_rules

    def _reload_if_needed(self):
        if not self.config_path or not self.config_path.is_file():
            self._compiled_regex = []
            self._compiled_terms = []
            self._mtime = None
            return
        mtime = self.config_path.stat().st_mtime
        if mtime == self._mtime:
            return
        data = json.loads(self.config_path.read_text(encoding='utf-8'))
        self._compile(data)
        self._mtime = mtime

    def apply(self, text):
        if not text:
            return text
        with self._lock:
            self._reload_if_needed()
            regex_rules = list(self._compiled_regex)
            term_rules = list(self._compiled_terms)
        out = text
        for pat, rep in regex_rules:
            out = pat.sub(rep, out)
        for pat, rep in term_rules:
            out = pat.sub(rep, out)
        return re.sub(r'[ \t]{2,}', ' ', out).strip()


class SileroVADSegmenter:
    """Segments 16kHz float32 audio into <= max_speech_duration speech chunks using silero_vad.onnx."""

    def __init__(
        self,
        model_path,
        sample_rate=16000,
        threshold=0.45,
        min_silence_duration=0.40,
        min_speech_duration=0.12,
        max_speech_duration=25.0,
        pad_seconds=0.08,
    ):
        self.model_path = Path(model_path)
        if not self.model_path.is_file():
            raise FileNotFoundError(f'Silero VAD model missing: {self.model_path}')
        self.sample_rate = sample_rate
        self.threshold = threshold
        self.min_silence_duration = min_silence_duration
        self.min_speech_duration = min_speech_duration
        self.max_speech_duration = max_speech_duration
        self.pad_seconds = pad_seconds
        self._lock = threading.Lock()
        self._vad = None
        self._window_size = 512

    def _ensure_loaded(self):
        if self._vad is not None:
            return self._vad
        import sherpa_onnx
        cfg = sherpa_onnx.VadModelConfig()
        cfg.silero_vad.model = str(self.model_path)
        cfg.silero_vad.threshold = self.threshold
        cfg.silero_vad.min_silence_duration = self.min_silence_duration
        cfg.silero_vad.min_speech_duration = self.min_speech_duration
        cfg.silero_vad.max_speech_duration = self.max_speech_duration
        cfg.sample_rate = self.sample_rate
        self._window_size = cfg.silero_vad.window_size
        self._vad = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=180)
        return self._vad

    def warmup(self):
        with self._lock:
            self._ensure_loaded()

    def segment(self, samples):
        import numpy as np
        with self._lock:
            vad = self._ensure_loaded()
            vad.reset()
            try:
                win = self._window_size
                total = len(samples)
                segments = []
                pad = np.zeros(int(self.sample_rate * self.pad_seconds), dtype=np.float32)

                for offset in range(0, total, win):
                    chunk = samples[offset:offset + win]
                    if len(chunk) < win:
                        padded = np.zeros(win, dtype=np.float32)
                        padded[:len(chunk)] = chunk
                        chunk = padded
                    vad.accept_waveform(chunk)
                    while not vad.empty():
                        seg = np.asarray(vad.front.samples, dtype=np.float32)
                        vad.pop()
                        if len(seg) > 0:
                            segments.append(np.concatenate([pad, seg, pad]) if len(pad) else seg)

                vad.flush()
                while not vad.empty():
                    seg = np.asarray(vad.front.samples, dtype=np.float32)
                    vad.pop()
                    if len(seg) > 0:
                        segments.append(np.concatenate([pad, seg, pad]) if len(pad) else seg)
                return segments
            finally:
                vad.reset()


def split_fixed_chunks(samples, sample_rate=16000, max_chunk_sec=25.0):
    max_len = int(sample_rate * max_chunk_sec)
    if len(samples) <= max_len:
        return [samples]
    return [samples[i:i + max_len] for i in range(0, len(samples), max_len)]


class SenseVoiceASR:
    name = 'SenseVoice (offline int8 + Silero VAD)'

    def __init__(
        self,
        model_dir,
        language='zh',
        num_threads=4,
        use_itn=True,
        vad_model_path=None,
        hotwords_path=None,
        max_chunk_sec=25.0,
    ):
        self.model_dir = Path(model_dir)
        self.model_path = self.model_dir / 'model.int8.onnx'
        if not self.model_path.is_file():
            self.model_path = self.model_dir / 'model.onnx'
        self.tokens_path = self.model_dir / 'tokens.txt'
        if not self.model_path.is_file() or not self.tokens_path.is_file():
            raise FileNotFoundError(f'SenseVoice model files missing in {self.model_dir}')
        self.language = language
        self.num_threads = num_threads
        self.use_itn = use_itn
        self.max_chunk_sec = max_chunk_sec
        self._lock = threading.Lock()
        self._recognizer = None
        self.vad = None
        if vad_model_path and Path(vad_model_path).is_file():
            self.vad = SileroVADSegmenter(vad_model_path, max_speech_duration=max_chunk_sec)
        else:
            self.name = 'SenseVoice (offline int8)'
        self.hotwords = HotwordProcessor(hotwords_path)
        self.last_stats = {}

    def _ensure_loaded(self):
        if self._recognizer is not None:
            return self._recognizer
        import sherpa_onnx
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(self.model_path),
            tokens=str(self.tokens_path),
            num_threads=self.num_threads,
            use_itn=self.use_itn,
            language=self.language,
            provider='cpu',
            debug=False,
        )
        return self._recognizer

    def warmup(self):
        with self._lock:
            self._ensure_loaded()
        if self.vad is not None:
            self.vad.warmup()

    def _decode_chunk(self, rec, samples, sample_rate):
        stream = rec.create_stream()
        stream.accept_waveform(sample_rate, samples)
        rec.decode_stream(stream)
        return clean_transcript(stream.result.text, raise_on_empty=False)

    def transcribe_samples(self, samples, sample_rate=16000):
        t0 = time.monotonic()
        total_sec = len(samples) / float(sample_rate)

        if self.vad is not None and sample_rate == self.vad.sample_rate:
            chunks = self.vad.segment(samples)
            vad_used = True
        else:
            chunks = split_fixed_chunks(samples, sample_rate, self.max_chunk_sec)
            vad_used = False

        if not chunks:
            self.last_stats = {
                'audio_sec': round(total_sec, 2),
                'speech_sec': 0.0,
                'segments': 0,
                'vad': vad_used,
                'elapsed_ms': int(round((time.monotonic() - t0) * 1000)),
            }
            raise RuntimeError('没有检测到有效语音')

        # Enforce hard chunk ceiling even if a custom VAD returns an oversized segment.
        bounded_chunks = []
        for seg in chunks:
            bounded_chunks.extend(split_fixed_chunks(seg, sample_rate, self.max_chunk_sec))

        speech_sec = sum(len(c) for c in bounded_chunks) / float(sample_rate)
        parts = []
        with self._lock:
            rec = self._ensure_loaded()
            for seg in bounded_chunks:
                part = self._decode_chunk(rec, seg, sample_rate)
                if part:
                    parts.append(part)

        merged = join_segments(parts)
        text = self.hotwords.apply(clean_transcript(merged, raise_on_empty=True))
        self.last_stats = {
            'audio_sec': round(total_sec, 2),
            'speech_sec': round(speech_sec, 2),
            'segments': len(bounded_chunks),
            'vad': vad_used,
            'elapsed_ms': int(round((time.monotonic() - t0) * 1000)),
        }
        return text

    def transcribe(self, pcm, sample_rate=16000):
        if len(pcm) < 8000:
            raise RuntimeError('录音时间太短，请按住下键说话')
        import numpy as np
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        return self.transcribe_samples(samples, sample_rate=sample_rate)

    def transcribe_wav(self, wav_path):
        import numpy as np
        with wave.open(str(wav_path), 'rb') as f:
            sr = f.getframerate()
            channels = f.getnchannels()
            sw = f.getsampwidth()
            if sw != 2:
                raise RuntimeError(f'Only 16-bit PCM WAV supported (got {sw * 8}-bit)')
            raw = f.readframes(f.getnframes())
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if channels > 1:
            arr = arr.reshape(-1, channels).mean(axis=1)
        if sr != 16000:
            # Linear resample to 16kHz for arbitrary WAV inputs.
            target_len = max(1, int(round(len(arr) * 16000.0 / sr)))
            xp = np.linspace(0.0, 1.0, len(arr), endpoint=False)
            x = np.linspace(0.0, 1.0, target_len, endpoint=False)
            arr = np.interp(x, xp, arr).astype(np.float32)
            sr = 16000
        return self.transcribe_samples(arr, sample_rate=sr)


class WhisperASR:
    name = 'Whisper.cpp (offline base)'

    def __init__(self, root, model_name='ggml-base.bin', hotwords_path=None):
        self.root = Path(root)
        self.cli = self.root / 'toolchain/whisper-build/bin/whisper-cli'
        self.model = self.root / 'models' / model_name
        self.hotwords = HotwordProcessor(hotwords_path)
        self.last_stats = {}

    def warmup(self):
        pass

    def transcribe(self, pcm, sample_rate=16000):
        if len(pcm) < 8000:
            raise RuntimeError('录音时间太短，请按住下键说话')
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix='voport-voice-') as temp:
            path = Path(temp) / 'speech.wav'
            with wave.open(str(path), 'wb') as f:
                f.setnchannels(1)
                f.setsampwidth(2)
                f.setframerate(sample_rate)
                f.writeframes(pcm)
            result = Path(temp) / 'result'
            _win_kw = {}
            if sys.platform == 'win32':
                _si = subprocess.STARTUPINFO()
                _si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                _si.wShowWindow = 0
                _win_kw = {
                    'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000),
                    'startupinfo': _si,
                }
            p = subprocess.run(
                [
                    str(self.cli),
                    '-m', str(self.model),
                    '-f', str(path),
                    '-l', 'zh',
                    '--prompt', '以下是普通话的简体中文语音输入，可能包含 Codex、Antigravity、Git、API 等词。',
                    '-otxt',
                    '-of', str(result),
                    '-nt', '-np',
                    '-t', '4',
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=120,
                **_win_kw,
            )
            if p.returncode:
                raise RuntimeError('Local speech recognition failed')
            text = result.with_suffix('.txt').read_text(encoding='utf-8', errors='replace').strip()
            cleaned = self.hotwords.apply(clean_transcript(text, raise_on_empty=True))
            self.last_stats = {
                'audio_sec': round(len(pcm) / float(sample_rate * 2), 2),
                'speech_sec': round(len(pcm) / float(sample_rate * 2), 2),
                'segments': 1,
                'vad': False,
                'elapsed_ms': int(round((time.monotonic() - t0) * 1000)),
            }
            return cleaned


def create_asr(root, engine='auto', language='zh', hotwords_path=None, models_dir=None):
    root = Path(root)
    if models_dir is not None:
        models_base = Path(models_dir).expanduser()
    elif (os.environ.get('VOPORT_MODELS_DIR') or os.environ.get('AI_PASSPORT_MODELS_DIR') or '').strip():
        models_base = Path((os.environ.get('VOPORT_MODELS_DIR') or os.environ.get('AI_PASSPORT_MODELS_DIR') or '').strip()).expanduser()
    else:
        models_base = root / 'models'
    sv_dir = models_base / SENSE_VOICE_DIR_NAME
    vad_path = models_base / SILERO_VAD_FILENAME
    hw_path = Path(hotwords_path) if hotwords_path else (root / 'host' / 'hotwords.json')
    if engine in ('auto', 'sensevoice'):
        try:
            import sherpa_onnx  # noqa: F401
            return SenseVoiceASR(
                sv_dir,
                language=language,
                vad_model_path=vad_path if vad_path.is_file() else None,
                hotwords_path=hw_path,
            )
        except Exception:
            if engine == 'sensevoice':
                raise
    return WhisperASR(root, hotwords_path=hw_path)


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser(description='Transcribe WAV file with offline SenseVoice + Silero VAD + hotwords')
    p.add_argument('wav', help='Path to 16-bit PCM WAV file (any length; auto-segmented by VAD)')
    p.add_argument('--engine', choices=['auto', 'sensevoice', 'whisper'], default='auto')
    p.add_argument('--hotwords', default=None, help='Optional custom hotwords.json path')
    a = p.parse_args()
    root = Path(__file__).resolve().parents[1]
    asr = create_asr(root, engine=a.engine, hotwords_path=a.hotwords)
    asr.warmup()
    if hasattr(asr, 'transcribe_wav'):
        text = asr.transcribe_wav(a.wav)
    else:
        with wave.open(a.wav, 'rb') as f:
            text = asr.transcribe(f.readframes(f.getnframes()), sample_rate=f.getframerate())
    print(json.dumps({'engine': asr.name, 'stats': asr.last_stats, 'text': text}, ensure_ascii=False, indent=2))
