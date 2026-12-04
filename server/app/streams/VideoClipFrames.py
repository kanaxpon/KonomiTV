import asyncio
import base64
import re
from collections import deque
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from time import monotonic
from uuid import uuid4

import anyio

from app.constants import LIBRARY_PATH
from app.models.RecordedProgram import RecordedProgram
from app.schemas import VideoClipFrame
from app.streams.VideoClipEncodingTask import (
    CLIP_DEINTERLACE,
    VideoClipEncodingError,
    VideoClipEncodingTask,
)


FRAME_LIMIT = 32
PREVIEW_SECONDS = 2
CACHE_SECONDS = 600


@dataclass(frozen=True)
class FrameWindow:
    owner_id: int
    video_id: int
    source: tuple[str, int, int, int, int]
    time_base: Fraction
    expires: float
    frames: list[VideoClipFrame]


# 参照と縮小画像は短時間だけ保持し、録画ファイルの更新時は参照を失効させる
windows: deque[FrameWindow] = deque(maxlen=12)
decoder = asyncio.Lock()


async def SourceIdentity(source: anyio.Path) -> tuple[str, int, int, int, int]:
    stat = await source.stat()
    return str(source), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


async def GetClipFrames(
    program: RecordedProgram, source: anyio.Path, owner_id: int, position_ms: int,
) -> list[VideoClipFrame]:
    identity = await SourceIdentity(source)
    for window in reversed(windows):
        if (window.expires > monotonic() and window.owner_id == owner_id and window.video_id == program.id
                and window.source == identity):
            times = window.frames
            # ウィンドウの端付近では、前後のフレームを増やすため再取得する
            if len(times) >= 5 and times[2].position_ms <= position_ms <= times[-3].position_ms:
                return times
    if decoder.locked():
        raise VideoClipEncodingError('FrameDecoderBusy')

    async with decoder, asyncio.timeout(12):
        input_format, info, streams = await VideoClipEncodingTask.probeSource(program, Path(source))
        video = next((stream for stream in streams if stream['codec_type'] == 'video'), None)
        if video is None:
            raise VideoClipEncodingError('InputStreamsUnavailable')
        format_start = Fraction(info['format'].get('start_time', '0'))
        origin = format_start
        if input_format == 'mpegts':
            origin = Fraction(video.get('start_time', str(format_start)))
        target = Fraction(position_ms, 1000) + origin
        seek = max(Fraction(0), target - format_start - Fraction(1, 4))
        clocks: set[Fraction] = set()
        stamps: list[tuple[int, int]] = []

        def ReadFramePTS(line: bytes) -> None:
            if b'[Parsed_showinfo_' not in line:
                return
            if match := re.search(rb'config in time_base: (\d+/\d+)', line):
                clocks.add(Fraction(match[1].decode()))
            if match := re.search(rb' pts:\s*(-?\d+)\s+pts_time:\S+(?:\s+duration:\s*(\d+))?', line):
                stamps.append((int(match[1]), int(match[2] or b'0')))

        # アナモルフィック録画も表示アスペクト比で縮小し、正方画素にする
        preview_filter = f"{CLIP_DEINTERLACE},scale='trunc(min(320,240*dar)/2)*2':'trunc(min(240,320/dar)/2)*2',setsar=1,showinfo"
        images = await VideoClipEncodingTask.runProcess(LIBRARY_PATH['FFmpeg'], [
            '-nostdin', '-hide_banner', '-loglevel', 'info', '-copyts', '-ss', f'{float(seek):.6f}',
            '-t', str(PREVIEW_SECONDS), '-threads', '1', '-protocol_whitelist', 'file', '-f', input_format, '-i', str(source),
            '-map', f'0:{video["index"]}', '-an', '-filter_threads', '1',
            '-vf', preview_filter,
            '-fps_mode', 'passthrough', '-frames:v', str(FRAME_LIMIT), '-c:v', 'mjpeg', '-threads', '1', '-f', 'image2pipe', 'pipe:1',
        ], on_diagnostic=ReadFramePTS, binary_output=True)

    packets = images.split(b'\xff\xd9')
    if len(clocks) != 1 or packets.pop() != b'' or not (2 <= len(packets) <= len(stamps)):
        raise VideoClipEncodingError('FrameTimelineUnavailable')
    time_base = clocks.pop()
    duration = program.recorded_video.duration
    frames: list[VideoClipFrame] = []
    for index, jpeg in enumerate(packets):
        pts, frame_duration = stamps[index]
        position_ms = round((pts * time_base - origin) * 1000)
        next_pts = stamps[index + 1][0] if index + 1 < len(stamps) else None
        # 最後のフレームでは持続時間が録画末尾と整合したときだけ境界として採用する
        if next_pts is None and frame_duration > 0 and abs(float((pts + frame_duration) * time_base - origin) - duration) < 0.10:
            next_pts = pts + frame_duration
        if next_pts is not None and not 0 < (next_pts - pts) * time_base <= Fraction(1, 2):
            raise VideoClipEncodingError('FrameTimelineUnavailable')
        if not jpeg.startswith(b'\xff\xd8'):
            raise VideoClipEncodingError('FrameTimelineUnavailable')
        if not 0 <= position_ms <= round(duration * 1000):
            continue
        frames.append(VideoClipFrame(
            first=seek == 0 and not frames, last=next_pts is not None and index + 1 == len(stamps),
            reference=uuid4().hex, pts=str(pts), next_pts=str(next_pts) if next_pts is not None else None,
            position_ms=position_ms,
            end_ms=min(round(duration * 1000), round((next_pts * time_base - origin) * 1000)) if next_pts is not None else None,
            image=base64.b64encode(jpeg + b'\xff\xd9').decode('ascii'),
        ))
    if (not frames or (not frames[0].first and position_ms < frames[0].position_ms)
            or (not frames[-1].last and position_ms > frames[-1].position_ms)):
        raise VideoClipEncodingError('FrameTimelineUnavailable')
    windows.append(FrameWindow(owner_id, program.id, identity, time_base, monotonic() + CACHE_SECONDS, frames))
    return frames


async def ResolveClipFrame(
    reference: str | None, program: RecordedProgram, source: anyio.Path, owner_id: int, position_ms: int, end: bool,
) -> tuple[int, Fraction] | None:
    if reference is None:
        return None
    identity = await SourceIdentity(source)
    for window in reversed(windows):
        if (window.owner_id != owner_id or window.video_id != program.id or window.source != identity
                or window.expires <= monotonic()):
            continue
        for frame in window.frames:
            if frame.reference != reference:
                continue
            pts = frame.next_pts if end else frame.pts
            expected = frame.end_ms if end else frame.position_ms
            if pts is not None and expected == position_ms:
                return int(pts), window.time_base
    raise VideoClipEncodingError('FrameReferenceExpired')
