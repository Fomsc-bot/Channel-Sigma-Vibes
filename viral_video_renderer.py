"""Deterministic 1080x1920@30fps kinetic HTML5 renderer piped in a single pass to BT.709 H.264 FFmpeg."""
from __future__ import annotations

import html
import json
import subprocess
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
WIDTH, HEIGHT, FPS = 1080, 1920, 30

PALETTES = {
    "stoic_ice": {
        "center": "#1b3554",
        "mid": "#152842",
        "edge": "#121e33",
        "accent": "#7dd3fc",
        "accent_rgb": "125, 211, 252",
        "pill_bg": "rgba(125, 211, 252, 0.16)",
    },
    "amber_gold": {
        "center": "#3b2612",
        "mid": "#291b0f",
        "edge": "#1b140d",
        "accent": "#fbbf24",
        "accent_rgb": "251, 191, 36",
        "pill_bg": "rgba(251, 191, 36, 0.16)",
    },
    "crimson_rose": {
        "center": "#44172a",
        "mid": "#311220",
        "edge": "#24111c",
        "accent": "#fb7185",
        "accent_rgb": "251, 113, 133",
        "pill_bg": "rgba(251, 113, 133, 0.16)",
    },
    "emerald_sage": {
        "center": "#14382c",
        "mid": "#112a21",
        "edge": "#10211b",
        "accent": "#34d399",
        "accent_rgb": "52, 211, 153",
        "pill_bg": "rgba(52, 211, 153, 0.16)",
    },
    "royal_violet": {
        "center": "#321a4c",
        "mid": "#25143a",
        "edge": "#1c122c",
        "accent": "#c084fc",
        "accent_rgb": "192, 132, 252",
        "pill_bg": "rgba(192, 132, 252, 0.16)",
    },
    "midnight_ember": {
        "center": "#401d18",
        "mid": "#2e1614",
        "edge": "#221414",
        "accent": "#fb923c",
        "accent_rgb": "251, 146, 60",
        "pill_bg": "rgba(251, 146, 60, 0.16)",
    },
}


def build_viral_short_html(script: dict, timed_beats: list[dict], total_duration: float) -> str:
    """Build a self-contained deterministic 1080x1920 kinetic Shorts HTML scene."""
    palette = PALETTES.get(script.get("theme_palette", "amber_gold"), PALETTES["amber_gold"])
    payload = {
        "totalMs": round(total_duration * 1000.0, 1),
        "category": script["category_pill"],
        "hookHeadline": script["hook_headline"],
        "commentTrigger": script["comment_trigger"],
        "accent": palette["accent"],
        "accentRgb": palette["accent_rgb"],
        "beats": timed_beats,
    }
    data_json = json.dumps(payload, ensure_ascii=False)
    safe_title = html.escape(script["youtube_title"])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>{safe_title}</title>
<style>
  * {{
    margin: 0;
    padding: 0;
    box-sizing: border-box;
  }}
  :root {{
    --center: {palette["center"]};
    --mid: {palette["mid"]};
    --edge: {palette["edge"]};
    --accent: {palette["accent"]};
    --accent-rgb: {palette["accent_rgb"]};
    --pill-bg: {palette["pill_bg"]};
    --serif: 'Georgia', 'Times New Roman', serif;
    --sans: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;
  }}
  html, body {{
    width: 1080px;
    height: 1920px;
    overflow: hidden;
    background: var(--edge);
    font-family: var(--sans);
    color: #f8fafc;
  }}
  .stage {{
    position: relative;
    width: 1080px;
    height: 1920px;
    overflow: hidden;
    background: radial-gradient(ellipse at 50% 42%, var(--center) 0%, var(--mid) 52%, var(--edge) 100%);
  }}
  canvas#fx {{
    position: absolute;
    inset: 0;
    width: 1080px;
    height: 1920px;
    z-index: 1;
  }}
  /* Top progress bar safely below Shorts top bar */
  .progress-wrap {{
    position: absolute;
    top: 150px;
    left: 84px;
    right: 120px;
    z-index: 4;
    display: flex;
    align-items: center;
    gap: 18px;
  }}
  .progress-track {{
    flex: 1;
    height: 8px;
    border-radius: 99px;
    background: rgba(255, 255, 255, 0.14);
    overflow: hidden;
  }}
  .progress-fill {{
    height: 100%;
    width: 0%;
    border-radius: 99px;
    background: linear-gradient(90deg, var(--accent), #ffffff);
  }}
  .beat-step {{
    font-size: 26px;
    font-weight: 700;
    letter-spacing: 0.12em;
    color: rgba(255, 255, 255, 0.72);
    min-width: 72px;
    text-align: right;
  }}

  /* Safe-zone center editorial stack: top >= 220px, right >= 135px, bottom <= 1450px */
  .safe-zone {{
    position: absolute;
    top: 230px;
    left: 84px;
    right: 130px;
    bottom: 450px;
    z-index: 3;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .header-block {{
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 24px;
  }}
  .category-pill {{
    display: inline-flex;
    align-items: center;
    gap: 12px;
    padding: 14px 28px;
    border-radius: 999px;
    background: var(--pill-bg);
    border: 2px solid rgba(var(--accent-rgb), 0.45);
    color: var(--accent);
    font-size: 28px;
    font-weight: 800;
    letter-spacing: 0.18em;
    text-transform: uppercase;
  }}
  .dot-live {{
    width: 14px;
    height: 14px;
    border-radius: 50%;
    background: var(--accent);
  }}
  .hook-headline {{
    font-family: var(--serif);
    font-size: 68px;
    line-height: 1.12;
    font-weight: 700;
    color: #ffffff;
    letter-spacing: -0.01em;
    text-shadow: 0 6px 28px rgba(0, 0, 0, 0.35);
  }}

  .center-card {{
    position: relative;
    padding: 46px 42px;
    border-radius: 34px;
    background: rgba(12, 16, 28, 0.36);
    border: 2px solid rgba(var(--accent-rgb), 0.28);
    backdrop-filter: blur(8px);
    display: flex;
    flex-direction: column;
    gap: 28px;
  }}
  .beat-kicker {{
    font-size: 32px;
    font-weight: 800;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--accent);
  }}
  .captions {{
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 14px 16px;
    font-family: var(--sans);
    font-size: 58px;
    line-height: 1.24;
    font-weight: 800;
  }}
  .word {{
    display: inline-block;
    padding: 4px 10px;
    border-radius: 14px;
    color: rgba(248, 250, 252, 0.42);
    transform-origin: center bottom;
  }}
  .word.past {{
    color: rgba(248, 250, 252, 0.94);
  }}
  .word.emph.past {{
    color: var(--accent);
  }}
  .word.active {{
    color: #101420;
    background: var(--accent);
    transform: scale(1.08);
    box-shadow: 0 8px 26px rgba(var(--accent-rgb), 0.45);
  }}

  .footer-zone {{
    display: flex;
    flex-direction: column;
    gap: 20px;
  }}
  .comment-cta {{
    padding: 24px 30px;
    border-radius: 24px;
    background: rgba(255, 255, 255, 0.09);
    border: 2px solid rgba(var(--accent-rgb), 0.42);
    font-size: 34px;
    line-height: 1.28;
    font-weight: 700;
    color: #ffffff;
    opacity: 0;
    transform: translateY(18px);
  }}
  .brand-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 26px;
    font-weight: 700;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: rgba(255, 255, 255, 0.56);
  }}
</style>
</head>
<body>
  <div class="stage">
    <canvas id="fx" width="1080" height="1920"></canvas>
    <div class="progress-wrap">
      <div class="progress-track"><div class="progress-fill" id="progressFill"></div></div>
      <div class="beat-step" id="beatStep">1 / 4</div>
    </div>
    <div class="safe-zone">
      <div class="header-block">
        <div class="category-pill"><span class="dot-live"></span><span id="categoryText"></span></div>
        <h1 class="hook-headline" id="hookHeadline"></h1>
      </div>
      <div class="center-card" id="centerCard">
        <div class="beat-kicker" id="beatKicker"></div>
        <div class="captions" id="captions"></div>
      </div>
      <div class="footer-zone">
        <div class="comment-cta" id="commentCta"></div>
        <div class="brand-row">
          <span>@SigmaVibes</span>
          <span id="loopHint">WATCH TO THE END</span>
        </div>
      </div>
    </div>
  </div>

<script>
(() => {{
  const DATA = {data_json};
  const canvas = document.getElementById("fx");
  const ctx = canvas.getContext("2d");
  const progressFill = document.getElementById("progressFill");
  const beatStep = document.getElementById("beatStep");
  const categoryText = document.getElementById("categoryText");
  const hookHeadline = document.getElementById("hookHeadline");
  const centerCard = document.getElementById("centerCard");
  const beatKicker = document.getElementById("beatKicker");
  const captionsEl = document.getElementById("captions");
  const commentCta = document.getElementById("commentCta");
  const loopHint = document.getElementById("loopHint");

  categoryText.textContent = DATA.category;
  hookHeadline.textContent = DATA.hookHeadline;
  commentCta.textContent = DATA.commentTrigger;

  // Deterministic seeded particles for smooth organic motion on every frame
  const particles = Array.from({{ length: 58 }}, (_, idx) => {{
    const s1 = Math.sin(idx * 12.9898) * 43758.5453;
    const s2 = Math.sin(idx * 78.233) * 43758.5453;
    const r1 = s1 - Math.floor(s1);
    const r2 = s2 - Math.floor(s2);
    return {{
      x0: r1 * 1080,
      y0: r2 * 1920,
      radius: 2.2 + (idx % 5) * 1.4,
      vy: 28 + (idx % 7) * 14,
      vx: ((idx % 2 === 0 ? 1 : -1) * (8 + (idx % 4) * 5)),
      phase: r1 * Math.PI * 2,
      alpha: 0.14 + (idx % 4) * 0.09,
    }};
  }});

  let activeBeatIdx = -1;
  let wordNodes = [];

  function renderBeatDOM(beatIdx) {{
    activeBeatIdx = beatIdx;
    const beat = DATA.beats[beatIdx];
    beatKicker.textContent = beat.on_screen_title;
    beatStep.textContent = `${{beatIdx + 1}} / ${{DATA.beats.length}}`;
    captionsEl.innerHTML = "";
    wordNodes = beat.words.map((w) => {{
      const span = document.createElement("span");
      span.className = "word" + (w.emphasis ? " emph" : "");
      span.textContent = w.word;
      captionsEl.appendChild(span);
      return span;
    }});
  }}

  function drawCanvas(tSec, beatIdx, beatProgress) {{
    ctx.clearRect(0, 0, 1080, 1920);

    // 1. Breathing radial glow orbs (keep edges well above black luminance)
    const orb1X = 540 + Math.sin(tSec * 0.45) * 140;
    const orb1Y = 660 + Math.cos(tSec * 0.35) * 110;
    const g1 = ctx.createRadialGradient(orb1X, orb1Y, 40, orb1X, orb1Y, 640);
    g1.addColorStop(0, `rgba(${{DATA.accentRgb}}, 0.20)`);
    g1.addColorStop(1, `rgba(${{DATA.accentRgb}}, 0.0)`);
    ctx.fillStyle = g1;
    ctx.fillRect(0, 0, 1080, 1920);

    const orb2X = 520 + Math.cos(tSec * 0.3) * 160;
    const orb2Y = 1280 + Math.sin(tSec * 0.4) * 120;
    const g2 = ctx.createRadialGradient(orb2X, orb2Y, 30, orb2X, orb2Y, 540);
    g2.addColorStop(0, "rgba(255, 255, 255, 0.08)");
    g2.addColorStop(1, "rgba(255, 255, 255, 0.0)");
    ctx.fillStyle = g2;
    ctx.fillRect(0, 0, 1080, 1920);

    // 2. Subtle rotating editorial ring behind center card
    ctx.save();
    ctx.translate(540, 930);
    ctx.rotate(tSec * 0.14);
    ctx.strokeStyle = `rgba(${{DATA.accentRgb}}, 0.14)`;
    ctx.lineWidth = 2;
    ctx.setLineDash([18, 22]);
    ctx.beginPath();
    ctx.arc(0, 0, 420 + Math.sin(tSec * 1.1) * 12, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();

    // 3. Beat transition light sweep (first 0.45s of beats 1..N)
    if (beatIdx > 0 && beatProgress < 0.18) {{
      const sweepAlpha = (1 - beatProgress / 0.18) * 0.16;
      ctx.fillStyle = `rgba(${{DATA.accentRgb}}, ${{sweepAlpha.toFixed(3)}})`;
      ctx.fillRect(0, 0, 1080, 1920);
    }}

    // 4. Floating bokeh/dust particles
    for (const p of particles) {{
      const x = ((p.x0 + p.vx * tSec + Math.sin(tSec * 1.3 + p.phase) * 18) % 1080 + 1080) % 1080;
      const y = ((p.y0 - p.vy * tSec) % 1920 + 1920) % 1920;
      const pulse = 0.65 + 0.35 * Math.sin(tSec * 2.2 + p.phase);
      ctx.beginPath();
      ctx.arc(x, y, p.radius, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(255, 255, 255, ${{(p.alpha * pulse).toFixed(3)}})`;
      ctx.fill();
    }}
  }}

  window.__setVideoTime = (tMs) => {{
    const clamped = Math.max(0, Math.min(DATA.totalMs, tMs));
    const tSec = clamped / 1000.0;
    const pct = DATA.totalMs > 0 ? (clamped / DATA.totalMs) * 100.0 : 0;
    progressFill.style.width = `${{pct.toFixed(2)}}%`;

    let beatIdx = DATA.beats.length - 1;
    for (let i = 0; i < DATA.beats.length; i++) {{
      if (clamped < DATA.beats[i].end_ms) {{
        beatIdx = i;
        break;
      }}
    }}
    if (beatIdx !== activeBeatIdx) {{
      renderBeatDOM(beatIdx);
    }}

    const beat = DATA.beats[beatIdx];
    const beatSpan = Math.max(1, beat.end_ms - beat.start_ms);
    const beatProgress = Math.max(0, Math.min(1, (clamped - beat.start_ms) / beatSpan));

    // Smooth card entrance on beat transitions (Beat 0 starts 100% visible at t=0!)
    if (beatIdx === 0) {{
      centerCard.style.opacity = "1";
      centerCard.style.transform = "translateY(0px) scale(1)";
    }} else {{
      const enterT = Math.min(1, (clamped - beat.start_ms) / 200.0);
      const ease = 1 - Math.pow(1 - enterT, 3);
      centerCard.style.opacity = (0.35 + 0.65 * ease).toFixed(3);
      centerCard.style.transform = `translateY(${{((1 - ease) * 22).toFixed(1)}}px) scale(${{(0.97 + 0.03 * ease).toFixed(4)}})`;
    }}

    // Word-by-word kinetic highlighting
    for (let i = 0; i < beat.words.length; i++) {{
      const w = beat.words[i];
      const node = wordNodes[i];
      const isEmph = w.emphasis ? " emph" : "";
      if (clamped >= w.start_ms && clamped < w.end_ms) {{
        node.className = "word active" + isEmph;
      }} else if (clamped >= w.end_ms) {{
        node.className = "word past" + isEmph;
      }} else {{
        node.className = "word" + isEmph;
      }}
    }}

    // Comment CTA reveal on final beat (or last 30% of video)
    const showCta = beatIdx === DATA.beats.length - 1 || clamped >= DATA.totalMs * 0.72;
    if (showCta) {{
      const ctaStart = Math.min(beat.start_ms, DATA.totalMs * 0.72);
      const ctaEase = Math.min(1, Math.max(0, (clamped - ctaStart) / 300.0));
      commentCta.style.opacity = ctaEase.toFixed(3);
      commentCta.style.transform = `translateY(${{((1 - ctaEase) * 16).toFixed(1)}}px)`;
      loopHint.textContent = "SAVE & SHARE";
    }} else {{
      commentCta.style.opacity = "0";
      loopHint.textContent = "WATCH TO THE END";
    }}

    drawCanvas(tSec, beatIdx, beatProgress);
  }};

  // Initialize exact t=0.00s frame immediately on load
  window.__setVideoTime(0);
}})();
</script>
</body>
</html>
"""


def _pipe_frames_to_ffmpeg(page, frame_count: int, duration: float, audio_wav: Path, target_mp4: Path, time_fn: str) -> None:
    """Stream exact 30fps PNG frames via pipe into single-pass BT.709 H.264 + AAC FFmpeg."""
    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "image2pipe", "-vcodec", "png", "-framerate", str(FPS), "-i", "-",
        "-i", str(audio_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1",
        "-t", f"{duration:.6f}",
        "-r", str(FPS),
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-profile:v", "high", "-level", "4.1",
        "-pix_fmt", "yuv420p",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-g", str(FPS), "-bf", "2",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        str(target_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for idx in range(frame_count):
            t_ms = idx * (1000.0 / FPS)
            page.evaluate(time_fn, t_ms)
            png_bytes = page.screenshot(type="png", scale="device", animations="allow")
            proc.stdin.write(png_bytes)
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace")
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"FFmpeg encoding failed (exit {ret}): {stderr}")
    except BrokenPipeError as error:
        stderr = proc.stderr.read().decode("utf-8", errors="replace")
        ret = proc.wait()
        raise RuntimeError(f"FFmpeg stopped accepting frames (exit {ret}): {stderr}") from error
    except Exception:
        proc.kill()
        proc.wait()
        raise


def render_viral_short(
    script: dict,
    timed_beats: list[dict],
    total_duration: float,
    audio_wav: Path,
    target_mp4: Path,
    scratch_dir: Path,
) -> Path:
    """Render a deterministic 1080x1920 viral Short HTML scene directly to final MP4."""
    scratch_dir.mkdir(parents=True, exist_ok=True)
    html_path = scratch_dir / "viral_scene.html"
    html_path.write_text(
        build_viral_short_html(script, timed_beats, total_duration),
        encoding="utf-8",
    )

    frame_count = max(1, int(round(total_duration * FPS)))
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(
                viewport={"width": WIDTH, "height": HEIGHT},
                device_scale_factor=1,
            )
            page.goto(html_path.resolve().as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready")
            _pipe_frames_to_ffmpeg(
                page,
                frame_count,
                total_duration,
                audio_wav,
                target_mp4,
                "t => window.__setVideoTime(t)",
            )
        finally:
            browser.close()
    return target_mp4


def render_legacy_html_scene(
    source_html: Path,
    duration: float,
    audio_wav: Path,
    target_mp4: Path,
) -> Path:
    """Fixed legacy HTML-to-video renderer: preserves artwork, restores 540x960@2x scale, fixes t=0 blank frame, adds ambient motion, and encodes single-pass BT.709."""
    frame_count = max(1, int(round(duration * FPS)))
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            # Restore 540x960 @ 2x so clamp(..., Xvw, Ypx) renders at intended mobile proportions (1080x1920 output)
            page = browser.new_page(
                viewport={"width": 540, "height": 960},
                device_scale_factor=2,
            )
            page.goto(source_html.resolve().as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready")
            page.evaluate("""() => {
                // Remove destructive reel-border-normalization that erased scene art (.balloon, .cord, .arch, .card)
                const bad = document.getElementById("reel-border-normalization");
                if (bad) bad.remove();
            }""")
            page.add_style_tag(content="""
                html, body {
                    width: 540px !important;
                    height: 960px !important;
                    margin: 0 !important;
                    padding: 0 !important;
                    overflow: hidden !important;
                    background: #141c2c !important;
                }
                body > .frame {
                    position: fixed !important;
                    inset: 0 !important;
                    width: 540px !important;
                    height: 960px !important;
                    max-width: none !important;
                    max-height: none !important;
                    aspect-ratio: auto !important;
                    border: 0 !important;
                    border-radius: 0 !important;
                    box-shadow: none !important;
                }
                .content {
                    padding: 18% 12% 28% 10% !important;
                }
                .cta {
                    bottom: 24% !important;
                }
            """)
            # Ensure non-black edge luminance + add ambient particles/progress bar so no frames ever freeze
            page.evaluate("""(totalMs) => {
                const frame = document.querySelector(".frame") || document.body;
                const canvas = document.createElement("canvas");
                canvas.width = 540;
                canvas.height = 960;
                canvas.style.cssText = "position:absolute;inset:0;width:100%;height:100%;z-index:1;pointer-events:none;";
                frame.prepend(canvas);
                const ctx = canvas.getContext("2d");

                const bar = document.createElement("div");
                bar.style.cssText = "position:absolute;top:11%;left:9%;right:12%;height:4px;background:rgba(255,255,255,0.16);border-radius:99px;z-index:9;overflow:hidden;";
                const fill = document.createElement("div");
                fill.style.cssText = "height:100%;width:0%;background:linear-gradient(90deg,#fbbf24,#fff);";
                bar.appendChild(fill);
                frame.appendChild(bar);

                // Ensure t=0 is never blank: reveal primary quote softly from frame 0
                const firstQuote = document.querySelector(".quote");
                if (firstQuote) {
                    firstQuote.style.setProperty("opacity", "1", "important");
                }

                const pts = Array.from({length: 36}, (_, i) => ({
                    x: ((i * 97) % 540), y: ((i * 173) % 960),
                    r: 1.2 + (i % 3) * 0.8, vy: 18 + (i % 5) * 7,
                }));

                document.getAnimations().forEach(a => a.pause());
                window.__setLegacyTime = (tMs) => {
                    document.getAnimations().forEach(a => { a.currentTime = tMs; });
                    fill.style.width = `${Math.min(100, (tMs / Math.max(1, totalMs)) * 100).toFixed(2)}%`;
                    const t = tMs / 1000.0;
                    ctx.clearRect(0, 0, 540, 960);
                    for (const p of pts) {
                        const y = ((p.y - p.vy * t) % 960 + 960) % 960;
                        ctx.fillStyle = "rgba(255,255,255,0.18)";
                        ctx.beginPath();
                        ctx.arc(p.x, y, p.r, 0, Math.PI * 2);
                        ctx.fill();
                    }
                };
                window.__setLegacyTime(0);
            }""", duration * 1000.0)
            _pipe_frames_to_ffmpeg(
                page,
                frame_count,
                duration,
                audio_wav,
                target_mp4,
                "t => window.__setLegacyTime(t)",
            )
        finally:
            browser.close()
    return target_mp4
