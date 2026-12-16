import asyncio
import logging
import os
import re
import time
import traceback
from typing import Optional, Union

import aiohttp
import yt_dlp
from py_yt import Playlist, VideosSearch
from pyrogram.enums import MessageEntityType
from pyrogram.types import Message

LOGGER = logging.getLogger(__name__)

# ---------------- Aoi Music API Configuration ----------------
# Base URL: https://host-repository.vercel.app (override via AOI_API_URL or API_URL)
API_URL = (
    os.environ.get("AOI_API_URL")
    or os.environ.get("API_URL")
    or "https://www.aoinetwork.in"
).strip().rstrip("/")

# Optional fallback keys list (or pass via AOI_API_KEY / API_KEY / AOI_API_KEYS env vars)
API_KEYS: list[str] = []


def _load_env_keys() -> None:
    raw_sources = [
        os.environ.get("AOI_API_KEYS", "aoi_music_7208d44abb6eba2a615a859450c5b8fedf84"),
        os.environ.get("API_KEYS", ""),
        os.environ.get("AOI_API_KEY", ""),
        os.environ.get("API_KEY", ""),
    ]
    collected: list[str] = []
    for raw in raw_sources:
        if not raw:
            continue
        for item in raw.split(","):
            key = item.strip()
            if key and key not in collected and key not in API_KEYS:
                collected.append(key)
    for key in reversed(collected):
        API_KEYS.insert(0, key)


_load_env_keys()

# ---------------- Smart API Key Rotation ----------------
# Jis key ka limit/coins khatam ho jaye usse KEY_COOLDOWN seconds ke liye skip kiya jata hai
# aur jo key chal rahi hai wahi sabse pehle try hoti hai.
KEY_COOLDOWN = 3600  # 1 hour cooldown before retrying a rate-limited key
_blocked_until: dict[str, float] = {}
_preferred_key: Optional[str] = None

DOWNLOAD_DIR = "downloads"
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def get_api_keys_in_order() -> list[str]:
    now = time.time()
    keys = [k for k in API_KEYS if _blocked_until.get(k, 0) <= now]
    if not keys:
        keys = list(API_KEYS)
    if _preferred_key in keys:
        keys.remove(_preferred_key)
        keys.insert(0, _preferred_key)
    return keys


def mark_key_bad(key: str) -> None:
    _blocked_until[key] = time.time() + KEY_COOLDOWN
    left = sum(1 for k in API_KEYS if _blocked_until.get(k, 0) <= time.time())
    LOGGER.warning(
        "[aoi-api] key ...%s quota/auth failed, %d/%d keys active",
        key[-4:],
        left,
        len(API_KEYS),
    )


def mark_key_good(key: str) -> None:
    global _preferred_key
    _preferred_key = key


def _is_limit(status: int, body: str = "", code: str = "") -> bool:
    c = (code or "").upper()
    if c in {"DAILY_LIMIT_REACHED", "INSUFFICIENT_COINS", "INVALID_API_KEY", "ACCOUNT_BANNED"}:
        return True
    b = (body or "").lower()
    return status in (401, 402, 403, 429) or any(
        w in b for w in ("limit", "quota", "expired", "invalid", "exceeded", "insufficient coins")
    )


def _extract_video_id(link: str) -> str:
    raw = str(link or "").strip()
    if not raw:
        return ""
    if _VIDEO_ID_RE.match(raw):
        return raw
    if "v=" in raw:
        vid = raw.split("v=")[-1].split("&")[0].split("?")[0].strip()
        if vid:
            return vid
    for marker in ("youtu.be/", "youtube.com/shorts/", "youtube.com/live/", "youtube.com/embed/"):
        if marker in raw:
            vid = raw.split(marker)[-1].split("?")[0].split("&")[0].split("/")[0].strip()
            if vid:
                return vid
    return raw


def time_to_seconds(time_val) -> int:
    stringt = str(time_val)
    return sum(int(x) * 60 ** i for i, x in enumerate(reversed(stringt.split(":"))))


async def _download_via_aoi_api(link: str, media_type: str) -> Optional[str]:
    video_id = _extract_video_id(link)
    if not video_id or len(video_id) < 3:
        return None

    ext = "mp4" if media_type == "video" else "mp3"
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.{ext}")
    if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
        return file_path

    keys = get_api_keys_in_order()
    if not keys:
        LOGGER.error("[aoi-api] No API key configured! Set AOI_API_KEY or API_KEY in environment.")
        return None

    tmp_path = f"{file_path}.part"
    total_timeout = 600 if media_type == "video" else 300
    endpoint = f"{API_URL}/api/{media_type}/{video_id}"

    try:
        async with aiohttp.ClientSession(
            headers={"User-Agent": "AoiMusicBot/1.0"}
        ) as session:
            for api_key in keys:
                try:
                    # 1. Request stream metadata from Aoi Music API
                    async with session.get(
                        endpoint,
                        headers={"X-API-Key": api_key, "Accept": "application/json"},
                        timeout=aiohttp.ClientTimeout(total=65),
                    ) as resp:
                        ctype = resp.headers.get("Content-Type", "").lower()

                        # Support direct binary stream if proxy returns raw media
                        if resp.status == 200 and "json" not in ctype:
                            with open(tmp_path, "wb") as f:
                                async for chunk in resp.content.iter_chunked(131072):
                                    f.write(chunk)
                            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                                os.replace(tmp_path, file_path)
                                mark_key_good(api_key)
                                return file_path
                            if os.path.exists(tmp_path):
                                os.remove(tmp_path)
                            continue

                        data = await resp.json(content_type=None) if "json" in ctype else None
                        if resp.status != 200 or not isinstance(data, dict) or not data.get("ok"):
                            err_code = data.get("code", "") if isinstance(data, dict) else ""
                            err_msg = (
                                data.get("error", "")
                                if isinstance(data, dict)
                                else (await resp.text())[:200]
                            )
                            LOGGER.warning(
                                "[aoi-api] %s key ...%s failed (%s %s): %s",
                                media_type,
                                api_key[-4:],
                                resp.status,
                                err_code,
                                err_msg,
                            )
                            if _is_limit(resp.status, err_msg, err_code):
                                mark_key_bad(api_key)
                            continue

                        stream_url = data.get("stream_url") or data.get("url")
                        if not stream_url:
                            LOGGER.warning("[aoi-api] missing stream URL for %s", video_id)
                            continue

                    # 2. Stream the prepared media file to disk atomically
                    async with session.get(
                        stream_url,
                        timeout=aiohttp.ClientTimeout(total=total_timeout),
                    ) as media_resp:
                        if media_resp.status != 200:
                            LOGGER.warning(
                                "[aoi-api] stream download failed for %s (status %s)",
                                video_id,
                                media_resp.status,
                            )
                            continue
                        with open(tmp_path, "wb") as f:
                            async for chunk in media_resp.content.iter_chunked(131072):
                                f.write(chunk)

                    if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                        os.replace(tmp_path, file_path)
                        mark_key_good(api_key)
                        return file_path
                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)
                except Exception:
                    LOGGER.error("[aoi-api] request error for key ...%s", api_key[-4:], exc_info=True)
                    if os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass
                    continue

        LOGGER.error(
            "[aoi-api] DOWNLOAD FAILED for %s (%s): no API key returned a valid file (API_URL=%s)",
            video_id,
            media_type,
            API_URL,
        )
        return None
    except Exception:
        LOGGER.error("[aoi-api] download crashed for %s", video_id, exc_info=True)
        for p in (tmp_path, file_path):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        return None


async def download_song(link: str) -> Optional[str]:
    return await _download_via_aoi_api(link, "audio")


async def download_video(link: str) -> Optional[str]:
    return await _download_via_aoi_api(link, "video")


class YouTubeAPI:
    def __init__(self):
        self.base = "https://www.youtube.com/watch?v="
        self.regex = r"(?:youtube\.com|youtu\.be)"
        self.status = "https://www.youtube.com/oembed?url="
        self.listbase = "https://youtube.com/playlist?list="
        self.reg = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")

    async def exists(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        return bool(re.search(self.regex, link))

    async def url(self, message_1: Message) -> Union[str, None]:
        messages = [message_1]
        if message_1.reply_to_message:
            messages.append(message_1.reply_to_message)
        for message in messages:
            if message.entities:
                for entity in message.entities:
                    if entity.type == MessageEntityType.URL:
                        text = message.text or message.caption
                        return text[entity.offset: entity.offset + entity.length]
            elif message.caption_entities:
                for entity in message.caption_entities:
                    if entity.type == MessageEntityType.TEXT_LINK:
                        return entity.url
        return None

    async def details(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        results = VideosSearch(link, limit=1)
        for result in (await results.next())["result"]:
            title = result["title"]
            duration_min = result["duration"]
            thumbnail = result["thumbnails"][0]["url"].split("?")[0]
            vidid = result["id"]
            duration_sec = int(time_to_seconds(duration_min)) if duration_min else 0
        return title, duration_min, duration_sec, thumbnail, vidid

    async def title(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        results = VideosSearch(link, limit=1)
        for result in (await results.next())["result"]:
            return result["title"]

    async def duration(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        results = VideosSearch(link, limit=1)
        for result in (await results.next())["result"]:
            return result["duration"]

    async def thumbnail(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        results = VideosSearch(link, limit=1)
        for result in (await results.next())["result"]:
            return result["thumbnails"][0]["url"].split("?")[0]

    async def video(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        try:
            downloaded_file = await download_video(link)
            if downloaded_file:
                return 1, downloaded_file
            return 0, "Video download failed"
        except Exception as e:
            return 0, f"Video download error: {e}"

    async def playlist(self, link, limit, user_id, videoid: Union[bool, str] = None):
        if videoid:
            link = self.listbase + link
        if "&" in link:
            link = link.split("&")[0]
        try:
            plist = await Playlist.get(link)
        except Exception:
            return []
        videos = plist.get("videos") or []
        ids = []
        for data in videos[:limit]:
            if not data:
                continue
            vid = data.get("id")
            if not vid:
                continue
            ids.append(vid)
        return ids

    async def track(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        results = VideosSearch(link, limit=1)
        for result in (await results.next())["result"]:
            title = result["title"]
            duration_min = result["duration"]
            vidid = result["id"]
            yturl = result["link"]
            thumbnail = result["thumbnails"][0]["url"].split("?")[0]
        track_details = {
            "title": title,
            "link": yturl,
            "vidid": vidid,
            "duration_min": duration_min,
            "thumb": thumbnail,
        }
        return track_details, vidid

    async def formats(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        ytdl_opts = {"quiet": True}
        ydl = yt_dlp.YoutubeDL(ytdl_opts)
        with ydl:
            formats_available = []
            r = ydl.extract_info(link, download=False)
            for fmt in r["formats"]:
                try:
                    if "dash" not in str(fmt["format"]).lower():
                        formats_available.append(
                            {
                                "format": fmt["format"],
                                "filesize": fmt.get("filesize"),
                                "format_id": fmt["format_id"],
                                "ext": fmt["ext"],
                                "format_note": fmt["format_note"],
                                "yturl": link,
                            }
                        )
                except Exception:
                    continue
        return formats_available, link

    async def slider(self, link: str, query_type: int, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        a = VideosSearch(link, limit=10)
        result = (await a.next()).get("result")
        title = result[query_type]["title"]
        duration_min = result[query_type]["duration"]
        vidid = result[query_type]["id"]
        thumbnail = result[query_type]["thumbnails"][0]["url"].split("?")[0]
        return title, duration_min, thumbnail, vidid

    async def download(
        self,
        link: str,
        mystic,
        video: Union[bool, str] = None,
        videoid: Union[bool, str] = None,
        songaudio: Union[bool, str] = None,
        songvideo: Union[bool, str] = None,
        format_id: Union[bool, str] = None,
        title: Union[bool, str] = None,
    ) -> tuple:
        if videoid:
            link = self.base + link
        try:
            if video:
                downloaded_file = await download_video(link)
            else:
                downloaded_file = await download_song(link)
            if downloaded_file:
                return downloaded_file, True
            return None, False
        except Exception:
            return None, False


YouTube = YouTubeAPI()
