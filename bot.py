import asyncio
import os
import subprocess
from collections import deque
from highrise import BaseBot, User
import yt_dlp

ICECAST_HOST = os.environ.get("ICECAST_HOST", "")
ICECAST_PORT = os.environ.get("ICECAST_PORT", "")
ICECAST_MOUNT = os.environ.get("ICECAST_MOUNT", "/listen.mp3")
ICECAST_PASSWORD = os.environ.get("ICECAST_PASSWORD", "")
ICECAST_USER = os.environ.get("ICECAST_USER", "source")

if not ICECAST_MOUNT.startswith("/"):
    ICECAST_MOUNT = "/" + ICECAST_MOUNT

YDL_OPTS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "default_search": "ytsearch1",
}


def find_audio(query: str):
    with yt_dlp.YoutubeDL(YDL_OPTS) as ydl:
        info = ydl.extract_info(query, download=False)
        if "entries" in info and info["entries"]:
            info = info["entries"][0]
        return info.get("title", query), info["url"]


class Bot(BaseBot):
    def __init__(self):
        super().__init__()
        self.queue = deque()
        self.current_title = None
        self.ffmpeg_proc = None
        self.player_task = None

    async def on_start(self, session_metadata) -> None:
        print("Highrise Radio Bot connected!")
        if not self.player_task or self.player_task.done():
            self.player_task = asyncio.create_task(self.player_loop())

    async def on_chat(self, user: User, message: str) -> None:
        msg = message.strip()
        lower = msg.lower()

        if lower.startswith("-play "):
            query = msg[6:].strip()
            if not query:
                await self.highrise.chat("Usage: -play <song name>")
                return
            await self.highrise.chat(f"Searching: {query}...")
            try:
                title, stream_url = await asyncio.to_thread(find_audio, query)
                self.queue.append((title, stream_url, user.username))
                await self.highrise.chat(f"Queued: {title} (by @{user.username})")
            except Exception as exc:
                await self.highrise.chat(f"Could not load song: {exc}")

        elif lower == "-skip":
            if self.ffmpeg_proc and self.ffmpeg_proc.poll() is None:
                self.ffmpeg_proc.terminate()
                await self.highrise.chat("Skipped current track.")
            else:
                await self.highrise.chat("Nothing is playing right now.")

        elif lower == "-np":
            if self.current_title:
                await self.highrise.chat(f"Now playing: {self.current_title}")
            else:
                await self.highrise.chat("Radio is idle. Type -play <song name>!")

        elif lower == "-queue":
            if not self.queue:
                await self.highrise.chat("Queue is empty.")
            else:
                items = [f"{i+1}. {t}" for i, (t, _, _) in enumerate(list(self.queue)[:5])]
                await self.highrise.chat("Up next:\n" + "\n".join(items))

        elif lower == "-stop":
            self.queue.clear()
            if self.ffmpeg_proc and self.ffmpeg_proc.poll() is None:
                self.ffmpeg_proc.terminate()
            self.current_title = None
            await self.highrise.chat("Stopped playback and cleared queue.")

    async def player_loop(self) -> None:
        icecast_url = f"icecast://{ICECAST_USER}:{ICECAST_PASSWORD}@{ICECAST_HOST}:{ICECAST_PORT}{ICECAST_MOUNT}"
        while True:
            if not self.queue:
                self.current_title = None
                await asyncio.sleep(1.0)
                continue

            title, audio_url, _ = self.queue.popleft()
            self.current_title = title
            try:
                await self.highrise.chat(f"Now playing: {title}")
            except Exception:
                pass

            cmd = [
                "ffmpeg",
                "-re",
                "-reconnect", "1",
                "-reconnect_streamed", "1",
                "-reconnect_delay_max", "5",
                "-i", audio_url,
                "-vn",
                "-c:a", "libmp3lame",
                "-b:a", "96k",
                "-ar", "44100",
                "-ac", "2",
                "-content_type", "audio/mpeg",
                "-f", "mp3",
                icecast_url,
            ]
            self.ffmpeg_proc = await asyncio.to_thread(
                lambda: subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            )
            while self.ffmpeg_proc.poll() is None:
                await asyncio.sleep(1.0)
            self.current_title = None
