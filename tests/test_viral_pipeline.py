"""Verification tests for the Sigma Vibes viral Shorts rendering and audio pipeline."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from viral_script_engine import (
    deterministic_fallback_script,
    extract_scene_context,
    visible_text,
)
from viral_video_renderer import render_viral_short
from voice_audio_engine import build_viral_audio

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


class ViralPipelineTests(unittest.TestCase):
    def test_extract_scene_context_and_fallback_script(self):
        sample = sorted((ROOT / "HTML Files That Needed To Convert To Video").glob("*.html"))[0]
        markup = sample.read_text(encoding="utf-8")
        ctx = extract_scene_context(markup, filename=sample.name)
        self.assertTrue(ctx["quote"])
        self.assertIn("Who told you", visible_text(markup))

        script = deterministic_fallback_script(ctx, source_markup=markup)
        self.assertGreaterEqual(len(script["beats"]), 3)
        self.assertLessEqual(len(script["youtube_title"]), 60)
        self.assertNotIn("#", script["youtube_title"])
        self.assertIn("#Shorts", script["youtube_hashtags"])
        self.assertEqual(len(script["facebook_hashtags"]), 2)

    def test_end_to_end_render_quality_and_zero_freeze(self):
        sample = sorted((ROOT / "HTML Files That Needed To Convert To Video").glob("*.html"))[0]
        markup = sample.read_text(encoding="utf-8")
        ctx = extract_scene_context(markup, filename=sample.name)
        script = deterministic_fallback_script(ctx, source_markup=markup)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            wav_path = tmp_dir / "master.wav"
            mp4_path = tmp_dir / "short.mp4"

            with patch("voice_audio_engine.ROTATION_FILE", tmp_dir / "music_rotation.json"):
                duration, timed_beats = build_viral_audio(script, wav_path, tmp_dir / "audio_scratch")
            self.assertGreaterEqual(duration, 12.0)
            self.assertEqual(len(timed_beats), len(script["beats"]))
            self.assertTrue(all(b["words"] for b in timed_beats))

            render_viral_short(script, timed_beats, duration, wav_path, mp4_path, tmp_dir / "render_scratch")
            self.assertTrue(mp4_path.exists())
            self.assertGreater(mp4_path.stat().st_size, 500_000)

            probe = subprocess.run([FFMPEG, "-i", str(mp4_path)], capture_output=True, text=True).stderr
            self.assertIn("1080x1920", probe)
            self.assertIn("bt709", probe)
            self.assertIn("30 fps", probe)
            self.assertIn("aac", probe)

            freeze = subprocess.run(
                [FFMPEG, "-i", str(mp4_path), "-vf", "freezedetect=n=-60dB:d=1.0", "-f", "null", "-"],
                capture_output=True,
                text=True,
            ).stderr
            self.assertNotIn("freeze_start", freeze, f"Unexpected frozen frames detected:\n{freeze}")


if __name__ == "__main__":
    unittest.main()
