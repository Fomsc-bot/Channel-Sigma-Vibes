#!/usr/bin/env python3
"""Produce and publish high-retention viral YouTube Shorts & Facebook Reels for Sigma Vibes."""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from viral_script_engine import (
    deterministic_fallback_script,
    extract_scene_context,
    generate_viral_script,
)
from viral_video_renderer import render_legacy_html_scene, render_viral_short
from voice_audio_engine import build_viral_audio

ROOT = Path(__file__).resolve().parent
INPUT_DIR = ROOT / "HTML Files That Needed To Convert To Video"
OUTPUT_DIR = ROOT / "outputs"
PUBLISH_STATE_FILE = ROOT / "content" / "publish_state.json"


def parse_duration(source: str) -> float:
    """Parse duration header comment from a legacy HTML scene."""
    match = re.search(r"DURATION\s*:\s*(\d+(?:\.\d+)?)\s*s?\b", source, re.I)
    if not match:
        raise ValueError("HTML header must specify a duration, for example DURATION: 8s")
    duration = float(match.group(1))
    if not 1 <= duration <= 180:
        raise ValueError(f"Unsupported duration: {duration}s")
    return duration


def upload_youtube(video: Path, metadata: dict) -> str:
    """Upload rendered Short to YouTube with public visibility."""
    credentials = Credentials(
        None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    youtube = build("youtube", "v3", credentials=credentials)
    category_id = os.environ.get("YT_CATEGORY_ID", "22")
    result = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": metadata["youtube_title"],
                "description": metadata["youtube_description"],
                "tags": metadata["youtube_keywords"],
                "categoryId": category_id,
                "defaultLanguage": "en",
            },
            "status": {
                "privacyStatus": "public",
                "selfDeclaredMadeForKids": False,
            },
        },
        media_body=MediaFileUpload(str(video), mimetype="video/mp4", resumable=True),
    ).execute()
    return result["id"]


def upload_facebook_reel(video: Path, metadata: dict) -> str:
    """Upload and publish a Reel to the configured Facebook Page."""
    page_id = os.environ["FB_PAGE_ID"]
    token = os.environ["FB_PAGE_ACCESS_TOKEN"]
    version = os.environ.get("FB_GRAPH_API_VERSION", "v26.0")
    api_root = f"https://graph.facebook.com/{version}"

    def post_form(url: str, fields: dict) -> dict:
        body = urllib.parse.urlencode(fields).encode()
        request = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            details = error.read().decode("utf-8", errors="replace").replace(token, "[REDACTED]")
            raise RuntimeError(f"Facebook API returned HTTP {error.code}: {details}") from error

    start = post_form(f"{api_root}/{page_id}/video_reels", {
        "upload_phase": "start",
        "access_token": token,
    })
    video_id = start.get("video_id")
    upload_url = start.get("upload_url")
    if not video_id or not upload_url:
        raise RuntimeError(f"Facebook Reel upload start returned an incomplete response: {start}")

    file_size = video.stat().st_size
    upload_request = urllib.request.Request(
        upload_url,
        data=video.read_bytes(),
        headers={
            "Authorization": f"OAuth {token}",
            "offset": "0",
            "file_size": str(file_size),
            "Content-Type": "application/octet-stream",
        },
    )
    try:
        with urllib.request.urlopen(upload_request, timeout=300) as response:
            uploaded = json.load(response)
    except urllib.error.HTTPError as error:
        details = error.read().decode("utf-8", errors="replace").replace(token, "[REDACTED]")
        raise RuntimeError(f"Facebook Reel upload returned HTTP {error.code}: {details}") from error
    if uploaded.get("success") is not True:
        raise RuntimeError(f"Facebook Reel upload was not confirmed: {uploaded}")

    facebook_tags = ["#fbreels"] + metadata["facebook_hashtags"] + ["#SigmaVibes"]
    facebook_caption = metadata["facebook_caption"] + "\n\n" + " ".join(facebook_tags)
    facebook_title = metadata["facebook_caption"].splitlines()[0][:100]

    finished = post_form(f"{api_root}/{page_id}/video_reels", {
        "upload_phase": "finish",
        "video_id": video_id,
        "video_state": "PUBLISHED",
        "title": facebook_title,
        "description": facebook_caption,
        "access_token": token,
    })
    if finished.get("success") is not True:
        raise RuntimeError(f"Facebook did not confirm publishing the Reel: {finished}")
    return video_id


def share_reel_to_facebook_groups(
    video_id: str,
    caption: str,
    token: str,
    group_ids: list[str],
    max_groups: int = 9,
) -> list[tuple[str, str]]:
    """Share a published Page Reel link to up to *max_groups* randomly chosen FB groups."""
    version = os.environ.get("FB_GRAPH_API_VERSION", "v26.0")
    api_root = f"https://graph.facebook.com/{version}"
    page_id = os.environ["FB_PAGE_ID"]
    reel_url = f"https://www.facebook.com/{page_id}/videos/{video_id}/"

    chosen = random.sample(group_ids, min(max_groups, len(group_ids)))
    results: list[tuple[str, str]] = []
    for gid in chosen:
        fields = urllib.parse.urlencode({
            "link": reel_url,
            "message": caption,
            "access_token": token,
        }).encode()
        req = urllib.request.Request(
            f"{api_root}/{gid}/feed",
            data=fields,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.load(resp)
            post_id = data.get("id", "unknown")
            results.append((gid, post_id))
            print(f"  Shared to group {gid} -> post {post_id}")
        except urllib.error.HTTPError as err:
            details = err.read().decode("utf-8", errors="replace").replace(token, "[REDACTED]")
            print(
                f"  WARNING: could not share to group {gid}: HTTP {err.code}: {details}",
                file=sys.stderr,
            )
        except Exception as err:
            print(f"  WARNING: could not share to group {gid}: {err}", file=sys.stderr)
    return results


def load_publish_state() -> dict:
    if not PUBLISH_STATE_FILE.exists():
        return {}
    return json.loads(PUBLISH_STATE_FILE.read_text(encoding="utf-8-sig"))


def save_publish_state(state: dict) -> None:
    PUBLISH_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    PUBLISH_STATE_FILE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Render and publish one viral Sigma Vibes Short.")
    parser.add_argument("--dry-run", action="store_true", help="Render video locally without uploading or deleting source.")
    parser.add_argument(
        "--render-mode",
        choices=("viral", "legacy_html"),
        default=os.environ.get("RENDER_MODE", "viral"),
        help="Video rendering pipeline mode.",
    )
    args = parser.parse_args(argv)

    dry_run = args.dry_run or os.environ.get("DRY_RUN", "").strip().lower() in {"1", "true", "yes"}
    gemini_key = os.environ.get("GEMINI_API_KEY", "")

    if not dry_run:
        if not gemini_key:
            raise RuntimeError("Set GEMINI_API_KEY for viral script and metadata generation")
        required = ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN", "FB_PAGE_ID", "FB_PAGE_ACCESS_TOKEN")
        missing = [key for key in required if not os.environ.get(key)]
        if missing:
            raise RuntimeError("Set these GitHub secrets before running: " + ", ".join(missing))

    candidates = sorted(INPUT_DIR.glob("*.html")) if INPUT_DIR.exists() else []
    source: Path | None = candidates[0] if candidates else None

    if source is not None:
        markup = source.read_text(encoding="utf-8")
        scene_context = extract_scene_context(markup, filename=source.name)
        state_key = source.name
        stem = source.stem
    else:
        autogen = os.environ.get("VIRAL_AUTOGEN_ON_EMPTY", "1").strip().lower() in {"1", "true", "yes"}
        if not autogen:
            print("No HTML scenes remain.")
            return
        scene_context = None
        markup = ""
        state_key = "autogen-viral-short"
        stem = "autogen-viral-short"

    if gemini_key:
        script = generate_viral_script(gemini_key, scene_context=scene_context, source_markup=markup)
    elif scene_context is not None:
        script = deterministic_fallback_script(scene_context, source_markup=markup)
    else:
        raise RuntimeError("Set GEMINI_API_KEY when generating autonomous viral Shorts")

    if source is None:
        stem = script["topic_slug"]

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    scratch_dir = OUTPUT_DIR / f"_scratch_{stem}"
    audio_wav = scratch_dir / f"{stem}-master.wav"
    final_mp4 = OUTPUT_DIR / f"{stem}.mp4"

    try:
        total_duration, timed_beats = build_viral_audio(script, audio_wav, scratch_dir)
        if args.render_mode == "legacy_html" and source is not None:
            legacy_dur = max(parse_duration(markup), total_duration)
            render_legacy_html_scene(source, legacy_dur, audio_wav, final_mp4)
        else:
            render_viral_short(script, timed_beats, total_duration, audio_wav, final_mp4, scratch_dir)
    finally:
        shutil.rmtree(scratch_dir, ignore_errors=True)

    print(f"Rendered {final_mp4.name} ({total_duration:.2f}s, mode={args.render_mode})")
    print(f"YouTube title: {script['youtube_title']}")
    print(f"Hook headline: {script['hook_headline']}")

    if dry_run:
        print("Dry-run enabled; skipping YouTube/Facebook uploads and source cleanup.")
        return

    state = load_publish_state()
    delivery = state.setdefault(state_key, {})

    if not delivery.get("youtube_video_id"):
        delivery["youtube_video_id"] = upload_youtube(final_mp4, script)
        save_publish_state(state)
    if not delivery.get("facebook_reel_id"):
        delivery["facebook_reel_id"] = upload_facebook_reel(final_mp4, script)
        save_publish_state(state)

    if source is not None:
        source.unlink()
    youtube_id, facebook_id = delivery["youtube_video_id"], delivery["facebook_reel_id"]
    state.pop(state_key, None)
    save_publish_state(state)

    print(f"Published {state_key} to YouTube ({youtube_id}) and Facebook ({facebook_id}).")

    raw_group_ids = os.environ.get("FB_GROUP_IDS", "")
    group_ids = [g.strip() for g in raw_group_ids.split(",") if g.strip()]
    if group_ids:
        facebook_tags = ["#fbreels"] + script["facebook_hashtags"] + ["#SigmaVibes"]
        group_caption = script["facebook_caption"] + "\n\n" + " ".join(facebook_tags)
        fb_token = os.environ["FB_PAGE_ACCESS_TOKEN"]
        print(f"Sharing Reel to {min(9, len(group_ids))} of {len(group_ids)} joined groups...")
        shares = share_reel_to_facebook_groups(facebook_id, group_caption, fb_token, group_ids)
        print(f"Successfully shared to {len(shares)} group(s).")
    else:
        print("FB_GROUP_IDS not set; skipping group shares.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Pipeline failed: {error}", file=sys.stderr)
        raise
