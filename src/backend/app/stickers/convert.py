"""Turn an uploaded picture or short video into a sticker: WebP (animated when the source moves), at most
STICKER_SIDE px on the long side, transparency kept, metadata dropped.

Both paths take the media decode slot (app/api/routes/media.py _image_slots, MEDIA_IMAGE_CONCURRENCY), so
stickers never decode alongside more photo uploads than the server allows. Videos are decoded by ffmpeg in a
child process with a time limit, CPU / memory / file-size rlimits, one thread, file protocol only, no audio;
it writes raw RGBA frames to a pipe and Pillow encodes the WebP.
"""

import io
import resource
import shutil
import subprocess
import tempfile
import warnings
from pathlib import Path

from PIL import Image, ImageSequence, UnidentifiedImageError

from app.api.routes.media import MAX_IMAGE_PIXELS, _image_slots
from app.core.config import settings
from app.core.security import ServerBusyError

STICKER_SIDE = 240
VIDEO_FPS = 12
MAX_IMAGE_UPLOAD = 2 * 1024 * 1024
MAX_VIDEO_UPLOAD = 10 * 1024 * 1024
MAX_SOURCE_FRAMES = 300
MAX_OUTPUT_FRAMES = 72
MAX_OUTPUT_BYTES = 1024 * 1024
IMAGE_TYPES = {"image/gif": "GIF", "image/webp": "WEBP", "image/png": "PNG", "image/jpeg": "JPEG"}
VIDEO_TYPES = {"video/mp4", "video/quicktime", "video/webm"}


class StickerError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 415) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _acquire() -> None:
    if not _image_slots.acquire(timeout=settings.MEDIA_IMAGE_WAIT_SECONDS):
        raise ServerBusyError("image processing is saturated")


def _encode(frames: list[Image.Image], durations: list[int], out_dir: Path) -> Path:
    """Write frames as a (possibly animated) WebP; lower the quality once if it comes out too big."""
    for quality in (80, 55):
        buf = io.BytesIO()
        if len(frames) == 1:
            frames[0].save(buf, format="WEBP", quality=quality, method=4)
        else:
            frames[0].save(buf, format="WEBP", save_all=True, append_images=frames[1:], duration=durations,
                           loop=0, quality=quality, method=4, minimize_size=True)
        if buf.tell() <= MAX_OUTPUT_BYTES:
            with tempfile.NamedTemporaryFile(dir=out_dir, prefix=".sticker-", delete=False) as out:
                out.write(buf.getvalue())
                return Path(out.name)
    raise StickerError("STICKER_TOO_LARGE", "表情太大了，换一个短一点或小一点的试试", 413)


def _fit(frame: Image.Image) -> Image.Image:
    rgba = frame.convert("RGBA")
    rgba.thumbnail((STICKER_SIDE, STICKER_SIDE), Image.Resampling.LANCZOS)
    clean = Image.new("RGBA", rgba.size)
    clean.paste(rgba)
    return clean


def _thin(frames: list[Image.Image], durations: list[int]) -> tuple[list[Image.Image], list[int]]:
    """Keep at most MAX_OUTPUT_FRAMES, giving a dropped frame's time to the frame kept before it."""
    if len(frames) <= MAX_OUTPUT_FRAMES:
        return frames, durations
    step = len(frames) / MAX_OUTPUT_FRAMES
    keep = {int(i * step) for i in range(MAX_OUTPUT_FRAMES)}
    out_f: list[Image.Image] = []
    out_d: list[int] = []
    for i, (f, d) in enumerate(zip(frames, durations, strict=True)):
        if i in keep:
            out_f.append(f)
            out_d.append(d)
        else:
            out_d[-1] += d
    return out_f, out_d


def image_to_sticker(raw_path: Path, mime_type: str, out_dir: Path) -> Path:
    """GIF / WebP (still or animated) / PNG / JPEG -> sticker WebP. Returns a temporary file in out_dir."""
    expected = IMAGE_TYPES[mime_type]
    _acquire()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(raw_path) as image:
                if image.format != expected:
                    raise StickerError("STICKER_INVALID_FILE", "文件格式和类型不符")
                n_frames = getattr(image, "n_frames", 1)
                pixels = image.width * image.height
                if pixels > MAX_IMAGE_PIXELS or (image.format != "JPEG" and pixels > settings.MEDIA_IMAGE_MAX_PIXELS):
                    raise StickerError("STICKER_INVALID_FILE", "图片尺寸太大")
                if n_frames > MAX_SOURCE_FRAMES or (n_frames > 1 and pixels * n_frames > 200_000_000):
                    raise StickerError("STICKER_INVALID_FILE", "动图帧数太多")
                if image.format == "JPEG":
                    image.draft("RGB", (STICKER_SIDE * 2, STICKER_SIDE * 2))
                frames: list[Image.Image] = []
                durations: list[int] = []
                for frame in ImageSequence.Iterator(image):
                    frames.append(_fit(frame))
                    durations.append(max(20, int(frame.info.get("duration") or 100)))
        frames, durations = _thin(frames, durations)
        return _encode(frames, durations, out_dir)
    except (UnidentifiedImageError, OSError, ValueError, EOFError,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise StickerError("STICKER_INVALID_FILE", "无法识别这张图片") from exc
    finally:
        _image_slots.release()


def valid_video_header(path: Path, mime_type: str) -> bool:
    with path.open("rb") as video:
        header = video.read(4096)
    if mime_type in ("video/mp4", "video/quicktime"):
        return (len(header) >= 16 and 8 <= int.from_bytes(header[:4], "big") <= path.stat().st_size
                and header[4:8] == b"ftyp")
    return header.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in header[:256]


def ffmpeg_available() -> bool:
    return shutil.which(settings.STICKER_FFMPEG) is not None


def _limits() -> None:  # runs in the child before exec
    cpu = int(settings.STICKER_FFMPEG_TIMEOUT_SECONDS) + 5
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_AS, (1024 * 1024 * 1024, 1024 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))  # writes only to the pipe


def _duration(raw_path: Path) -> float | None:
    probe = shutil.which(settings.STICKER_FFPROBE)
    if probe is None:
        return None
    try:
        done = subprocess.run(
            [probe, "-v", "error", "-protocol_whitelist", "file", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(raw_path)],
            capture_output=True, timeout=10, preexec_fn=_limits, check=False,
        )
        return float(done.stdout.strip() or b"nan") if done.returncode == 0 else None
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return None


def video_to_sticker(raw_path: Path, mime_type: str, out_dir: Path) -> tuple[Path, bool]:
    """mp4 / mov / webm -> animated sticker WebP of the first STICKER_VIDEO_MAX_SECONDS at VIDEO_FPS, no audio.
    Returns (temporary file in out_dir, whether the clip was cut)."""
    if not valid_video_header(raw_path, mime_type):
        raise StickerError("STICKER_INVALID_FILE", "无法识别这个视频")
    ffmpeg = shutil.which(settings.STICKER_FFMPEG)
    if ffmpeg is None:
        raise StickerError("STICKER_VIDEO_UNAVAILABLE", "暂时不能把视频做成表情", 503)
    seconds = settings.STICKER_VIDEO_MAX_SECONDS
    side = STICKER_SIDE
    frame_bytes = side * side * 4
    max_frames = seconds * VIDEO_FPS
    _acquire()
    try:
        length = _duration(raw_path)
        cmd = [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "1",
            "-protocol_whitelist", "file", "-t", str(seconds), "-i", str(raw_path),
            "-map", "0:v:0", "-an", "-sn", "-dn",
            "-vf", (f"fps={VIDEO_FPS},scale={side}:{side}:force_original_aspect_ratio=decrease:flags=lanczos,"
                    f"pad={side}:{side}:(ow-iw)/2:(oh-ih)/2:color=0x00000000,format=rgba"),
            "-frames:v", str(max_frames), "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1",
        ]
        try:
            done = subprocess.run(cmd, capture_output=True, timeout=settings.STICKER_FFMPEG_TIMEOUT_SECONDS,
                                  preexec_fn=_limits, check=False)
        except subprocess.TimeoutExpired as exc:
            raise StickerError("STICKER_VIDEO_TIMEOUT", "视频处理超时，换一个短一点的试试", 422) from exc
        data = done.stdout
        count = min(len(data) // frame_bytes, max_frames)
        if done.returncode != 0 or count == 0:
            raise StickerError("STICKER_INVALID_FILE", "无法识别这个视频")
        frames = [Image.frombuffer("RGBA", (side, side), data[i * frame_bytes:(i + 1) * frame_bytes], "raw", "RGBA", 0, 1)
                  for i in range(count)]
        box = frames[0].getchannel("A").getbbox() or (0, 0, side, side)
        frames = [f.crop(box) for f in frames]
        trimmed = (length is not None and length > seconds + 0.05) or count >= max_frames and length is None
        return _encode(frames, [round(1000 / VIDEO_FPS)] * count, out_dir), bool(trimmed)
    finally:
        _image_slots.release()
