"""Neural voiceover synthesis, word-level timing alignment, SFX, and broadcast audio mastering."""
from __future__ import annotations

import json
import os
import random
import re
import subprocess
from collections import Counter
from pathlib import Path

import httpx
import imageio_ffmpeg
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent
MUSIC_DIR = ROOT / "Background_Music"
ROTATION_FILE = ROOT / "content" / "music_rotation.json"
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

TARGET_SR = 44100
KOKORO_CACHE_DIR = Path(os.environ.get("KOKORO_CACHE_DIR", Path.home() / ".cache" / "kokoro-onnx"))
KOKORO_MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
KOKORO_VOICES_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"

_KOKORO_INSTANCE = None


def _ensure_kokoro_models() -> tuple[Path, Path]:
    KOKORO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    model_path = KOKORO_CACHE_DIR / "kokoro-v1.0.onnx"
    voices_path = KOKORO_CACHE_DIR / "voices-v1.0.bin"
    for dest, url in ((model_path, KOKORO_MODEL_URL), (voices_path, KOKORO_VOICES_URL)):
        if dest.exists() and dest.stat().st_size > 1_000_000:
            continue
        tmp = dest.with_suffix(".part")
        with httpx.stream("GET", url, follow_redirects=True, timeout=180) as resp:
            resp.raise_for_status()
            with open(tmp, "wb") as handle:
                for chunk in resp.iter_bytes(1024 * 256):
                    handle.write(chunk)
        tmp.replace(dest)
    return model_path, voices_path


def _get_kokoro():
    global _KOKORO_INSTANCE
    if _KOKORO_INSTANCE is None:
        from kokoro_onnx import Kokoro

        model_path, voices_path = _ensure_kokoro_models()
        _KOKORO_INSTANCE = Kokoro(str(model_path), str(voices_path))
    return _KOKORO_INSTANCE


def _resample_linear(samples: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or len(samples) == 0:
        return samples.astype(np.float32, copy=False)
    dst_len = max(1, int(round(len(samples) * dst_sr / src_sr)))
    x_old = np.linspace(0.0, 1.0, len(samples), endpoint=False)
    x_new = np.linspace(0.0, 1.0, dst_len, endpoint=False)
    return np.interp(x_new, x_old, samples).astype(np.float32)


def _trim_silence(samples: np.ndarray, sr: int, threshold: float = 0.008, pad_sec: float = 0.03) -> np.ndarray:
    if len(samples) == 0:
        return samples
    peak = float(np.max(np.abs(samples)))
    if peak <= 1e-6:
        return samples
    active = np.where(np.abs(samples) > max(threshold, peak * 0.02))[0]
    if len(active) == 0:
        return samples
    pad = int(pad_sec * sr)
    start = max(0, int(active[0]) - pad)
    end = min(len(samples), int(active[-1]) + pad + 1)
    return samples[start:end]


def _synth_beat_kokoro(text: str, voice: str, speed: float = 1.06) -> np.ndarray:
    kokoro = _get_kokoro()
    samples, sr = kokoro.create(text=text, voice=voice, speed=speed, lang="en-us")
    mono = np.asarray(samples, dtype=np.float32)
    if mono.ndim > 1:
        mono = mono.mean(axis=1)
    mono = _resample_linear(mono, sr, TARGET_SR)
    return _trim_silence(mono, TARGET_SR)


def _synth_beat_gtts(text: str, scratch_dir: Path, idx: int) -> np.ndarray:
    from gtts import gTTS

    mp3_path = scratch_dir / f"gtts_beat_{idx}.mp3"
    wav_path = scratch_dir / f"gtts_beat_{idx}.wav"
    gTTS(text=text, lang="en", slow=False).save(str(mp3_path))
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(mp3_path),
            "-filter:a", "atempo=1.12",
            "-ar", str(TARGET_SR), "-ac", "1",
            str(wav_path),
        ],
        check=True,
    )
    data, _ = sf.read(str(wav_path), dtype="float32")
    mp3_path.unlink(missing_ok=True)
    wav_path.unlink(missing_ok=True)
    return _trim_silence(np.asarray(data, dtype=np.float32), TARGET_SR)


def _synthesize_text(text: str, voice: str, scratch_dir: Path, idx: int) -> np.ndarray:
    try:
        return _synth_beat_kokoro(text, voice=voice)
    except Exception as kokoro_err:
        print(f"WARNING: Kokoro TTS failed ({kokoro_err}); falling back to gTTS.", flush=True)
        return _synth_beat_gtts(text, scratch_dir, idx)


def _estimate_word_timings(
    narration: str,
    start_ms: float,
    end_ms: float,
    emphasis_words: list[str],
) -> list[dict]:
    words = narration.split()
    if not words:
        return []
    emphasis_set = {re.sub(r"[^a-z0-9']", "", w.lower()) for w in emphasis_words if w.strip()}
    weights: list[float] = []
    for word in words:
        alnum = len(re.sub(r"[^a-zA-Z0-9]", "", word))
        pause_bonus = 2.6 if word.endswith((".", "!", "?")) else (1.5 if word.endswith((",", ";", ":", "—")) else 0.0)
        weights.append(max(2.0, alnum * 0.85 + 1.8 + pause_bonus))

    total_weight = sum(weights)
    span_ms = max(200.0, end_ms - start_ms)
    cursor = start_ms
    timings: list[dict] = []
    for i, (word, w) in enumerate(zip(words, weights)):
        dur = span_ms * (w / total_weight)
        w_end = end_ms if i == len(words) - 1 else cursor + dur
        clean = re.sub(r"[^a-z0-9']", "", word.lower())
        timings.append({
            "word": word,
            "start_ms": round(cursor, 1),
            "end_ms": round(w_end, 1),
            "emphasis": bool(clean and clean in emphasis_set),
        })
        cursor = w_end
    return timings


def _build_sfx_track(total_samples: int, beat_starts_ms: list[float]) -> np.ndarray:
    """Synthesize subtle copyright-free intro sub-impact and beat transition swells."""
    sfx = np.zeros(total_samples, dtype=np.float32)

    # 1) Warm intro sub-pulse at t = 0.00s (grabs scroll attention without clipping)
    imp_len = min(total_samples, int(0.45 * TARGET_SR))
    if imp_len > 0:
        t = np.arange(imp_len, dtype=np.float32) / TARGET_SR
        freq = 68.0 - 30.0 * (t / 0.45)
        phase = 2.0 * np.pi * np.cumsum(freq) / TARGET_SR
        env = np.exp(-t * 8.5) * np.minimum(1.0, t / 0.012)
        sfx[:imp_len] += 0.22 * np.sin(phase) * env

    # 2) Gentle airy transition shimmer at beat changes (beat 2..N)
    rng = np.random.default_rng(42)
    for start_ms in beat_starts_ms[1:]:
        center = int((start_ms / 1000.0) * TARGET_SR)
        half = int(0.16 * TARGET_SR)
        lo = max(0, center - half)
        hi = min(total_samples, center + half)
        seg_len = hi - lo
        if seg_len <= 16:
            continue
        t_norm = np.linspace(-1.0, 1.0, seg_len, dtype=np.float32)
        env = np.exp(-5.5 * (t_norm ** 2))
        noise = rng.normal(0.0, 1.0, seg_len).astype(np.float32)
        # Smooth noise (simple moving average low-pass) for soft airy whoosh
        kernel = np.ones(25, dtype=np.float32) / 25.0
        airy = np.convolve(noise, kernel, mode="same")
        tone = np.sin(2.0 * np.pi * 528.0 * np.arange(seg_len, dtype=np.float32) / TARGET_SR)
        sfx[lo:hi] += (0.045 * airy + 0.025 * tone) * env

    return sfx


def select_music() -> Path:
    """Select the least-recently-used background music track and persist rotation."""
    tracks = sorted(
        p for p in MUSIC_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".mp3", ".m4a", ".wav", ".aac"}
    )
    if not tracks:
        raise FileNotFoundError(f"No music tracks found in {MUSIC_DIR}")
    history = json.loads(ROTATION_FILE.read_text(encoding="utf-8-sig")) if ROTATION_FILE.exists() else {}
    counts = Counter(history)
    least = min(counts.get(track.name, 0) for track in tracks)
    selected = random.choice([t for t in tracks if counts.get(t.name, 0) == least])
    history[selected.name] = counts.get(selected.name, 0) + 1
    ROTATION_FILE.parent.mkdir(parents=True, exist_ok=True)
    ROTATION_FILE.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")
    return selected


def _decode_music_stereo(music_path: Path, total_samples: int) -> np.ndarray:
    """Decode and loop background music into exact stereo float32 length."""
    duration_sec = total_samples / TARGET_SR
    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error",
        "-stream_loop", "-1",
        "-i", str(music_path),
        "-t", f"{duration_sec + 0.5:.3f}",
        "-ar", str(TARGET_SR),
        "-ac", "2",
        "-f", "f32le",
        "pipe:1",
    ]
    raw = subprocess.check_output(cmd)
    audio = np.frombuffer(raw, dtype=np.float32)
    if len(audio) % 2 != 0:
        audio = audio[:-1]
    stereo = audio.reshape(-1, 2)
    if len(stereo) < total_samples:
        repeats = int(np.ceil(total_samples / max(1, len(stereo))))
        stereo = np.tile(stereo, (repeats, 1))
    return stereo[:total_samples].copy()


def _compute_ducking_envelope(voice_mono: np.ndarray) -> np.ndarray:
    """Smoothly duck music whenever speech is present (120ms attack/release)."""
    win = int(0.12 * TARGET_SR)
    energy = np.abs(voice_mono)
    kernel = np.ones(max(1, win), dtype=np.float32) / max(1, win)
    smooth = np.convolve(energy, kernel, mode="same")
    speech_mask = np.clip((smooth - 0.012) / 0.03, 0.0, 1.0)
    # 0.28 in silence gaps, ducked to 0.11 underneath voiceover
    return (0.28 - 0.17 * speech_mask).astype(np.float32)


def build_viral_audio(script: dict, output_wav: Path, scratch_dir: Path) -> tuple[float, list[dict]]:
    """Generate voiceover + word timings + SFX + ducked music, and master to broadcast loudness.

    Returns (total_duration_seconds, timed_beats).
    """
    scratch_dir.mkdir(parents=True, exist_ok=True)
    voice_name = script.get("voice", "am_michael")

    beat_clips: list[np.ndarray] = []
    for idx, beat in enumerate(script["beats"]):
        clip = _synthesize_text(beat["narration"], voice=voice_name, scratch_dir=scratch_dir, idx=idx)
        # Peak-normalize each beat gently so voice level is consistent
        peak = float(np.max(np.abs(clip))) if len(clip) else 0.0
        if peak > 1e-5:
            clip = clip * (0.85 / peak)
        beat_clips.append(clip)

    lead_in_samples = int(0.06 * TARGET_SR)
    gap_after_hook = int(0.16 * TARGET_SR)
    gap_standard = int(0.24 * TARGET_SR)
    tail_pad_samples = int(0.55 * TARGET_SR)

    cursor = lead_in_samples
    timed_beats: list[dict] = []
    beat_segments: list[tuple[int, np.ndarray]] = []
    for idx, (beat, clip) in enumerate(zip(script["beats"], beat_clips)):
        start_sample = cursor
        end_sample = cursor + len(clip)
        start_ms = (start_sample / TARGET_SR) * 1000.0
        end_ms = (end_sample / TARGET_SR) * 1000.0
        words = _estimate_word_timings(
            beat["narration"], start_ms, end_ms, beat.get("emphasis_words", [])
        )
        beat_segments.append((start_sample, clip))
        gap = gap_after_hook if idx == 0 else gap_standard
        visual_end_sample = end_sample + (gap if idx < len(beat_clips) - 1 else tail_pad_samples)
        timed_beats.append({
            "index": idx,
            "on_screen_title": beat["on_screen_title"],
            "emphasis_words": beat.get("emphasis_words", []),
            "narration": beat["narration"],
            "start_ms": round(start_ms, 1),
            "speech_end_ms": round(end_ms, 1),
            "end_ms": round((visual_end_sample / TARGET_SR) * 1000.0, 1),
            "words": words,
        })
        cursor = visual_end_sample

    total_samples = max(int(12.0 * TARGET_SR), cursor)
    # Round total_samples cleanly to exact 30fps frame boundary
    frame_samples = TARGET_SR // 30
    total_samples = int(np.ceil(total_samples / frame_samples) * frame_samples)
    total_duration = total_samples / TARGET_SR
    if timed_beats:
        timed_beats[-1]["end_ms"] = round(total_duration * 1000.0, 1)

    voice_mono = np.zeros(total_samples, dtype=np.float32)
    for start_sample, clip in beat_segments:
        end_sample = min(total_samples, start_sample + len(clip))
        voice_mono[start_sample:end_sample] = clip[: end_sample - start_sample]

    sfx_mono = _build_sfx_track(total_samples, [b["start_ms"] for b in timed_beats])

    music_path = select_music()
    music_stereo = _decode_music_stereo(music_path, total_samples)
    duck_env = _compute_ducking_envelope(voice_mono)[:, None]
    music_stereo *= duck_env

    # Smooth fade-out at tail for clean looping
    fade_samples = min(total_samples, int(0.35 * TARGET_SR))
    if fade_samples > 0:
        fade_curve = np.linspace(1.0, 0.15, fade_samples, dtype=np.float32)[:, None]
        music_stereo[-fade_samples:] *= fade_curve

    center_mono = (0.95 * voice_mono + sfx_mono)[:, None]
    mixed = music_stereo + np.repeat(center_mono, 2, axis=1)
    peak = float(np.max(np.abs(mixed)))
    if peak > 0.96:
        mixed *= 0.96 / peak

    raw_wav = scratch_dir / "raw_mix.wav"
    sf.write(str(raw_wav), mixed, TARGET_SR, subtype="FLOAT")

    # Master to YouTube/Reels standard -14 LUFS with true peak ceiling -1.5 dBTP
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(raw_wav),
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-ar", str(TARGET_SR), "-ac", "2",
            str(output_wav),
        ],
        check=True,
    )
    raw_wav.unlink(missing_ok=True)
    return total_duration, timed_beats
