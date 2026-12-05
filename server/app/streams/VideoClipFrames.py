import asyncio
import base64
import re
from collections import deque
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from time import monotonic
from typing import Literal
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


def CoversClipPosition(
    frames: list[VideoClipFrame], position_ms: int, direction: Literal[-1, 0, 1], anchor_pts: str | None,
    neighbors: int = 1,
) -> bool:
    """ 要求したコマを特定でき、指定方向の隣接コマまたは録画端を確認できるか判定する。 """
    if not frames:
        return False
    if anchor_pts is not None:
        index = next((index for index, frame in enumerate(frames) if frame.pts == anchor_pts), -1)
        if index < 0 or frames[index].position_ms != position_ms:
            return False
    else:
        index = next((index for index in range(len(frames) - 1, -1, -1) if frames[index].position_ms <= position_ms), -1)
        if index < 0:
            if not frames[0].first:
                return False
            index = 0
        if index == len(frames) - 1 and not frames[index].last:
            end_ms = frames[index].end_ms
            if position_ms != frames[index].position_ms and (end_ms is None or position_ms >= end_ms):
                return False
    if direction < 0:
        return index >= neighbors or frames[0].first
    if direction > 0:
        return len(frames) - index > neighbors or frames[-1].last
    return True


async def GetClipFrames(
    program: RecordedProgram, source: anyio.Path, owner_id: int, position_ms: int,
    direction: Literal[-1, 0, 1] = 0, anchor_pts: str | None = None,
) -> list[VideoClipFrame]:
    identity = await SourceIdentity(source)
    for window in reversed(windows):
        if (window.expires > monotonic() and window.owner_id == owner_id and window.video_id == program.id
                and window.source == identity and CoversClipPosition(window.frames, position_ms, direction, anchor_pts, 3)):
            return window.frames
    # 素早くシークされた場合、切断済みリクエストがデコーダーを返すまで短時間だけ待つ。
    try:
        async with asyncio.timeout(0.75):
            await decoder.acquire()
    except TimeoutError as error:
        raise VideoClipEncodingError('FrameDecoderBusy') from error

    try:
        async with asyncio.timeout(12):
            input_format, info, streams = await VideoClipEncodingTask.probeSource(program, Path(source))
            video = next((stream for stream in streams if stream['codec_type'] == 'video'), None)
            if video is None:
                raise VideoClipEncodingError('InputStreamsUnavailable')
            format_start = Fraction(info['format'].get('start_time', '0'))
            origin = Fraction(video.get('start_time', str(format_start))) if input_format == 'mpegts' else format_start
            target = Fraction(position_ms, 1000) + origin - format_start
            duration = program.recorded_video.duration
            # フレームの移動には PTS を使う。ここではデコード開始位置だけを移動方向に応じて調整する。
            frame_rate = min(120, max(12, program.recorded_video.video_frame_rate))
            context = Fraction(round(1000 * (FRAME_LIMIT * (0.6 if direction == -1 else 0.3) / frame_rate)), 1000)
            attempted: set[Fraction] = set()
            for _ in range(4):
                seek = max(Fraction(0), target - context)
                if seek in attempted:
                    break
                attempted.add(seek)
                # 末尾近くは時間打ち切りを外し、上限に届かなければデコーダーが EOF を読んだと判定できる。
                read_to_eof = float(seek + format_start - origin) + PREVIEW_SECONDS >= duration
                frames, time_base = await DecodeClipWindow(source, input_format, video['index'], seek, origin, duration, read_to_eof)
                if CoversClipPosition(frames, position_ms, direction, anchor_pts):
                    windows.append(FrameWindow(owner_id, program.id, identity, time_base, monotonic() + CACHE_SECONDS, frames))
                    return frames
                # 直前の取得範囲から、対象コマをウィンドウの内側へ戻す。PTS が無い区間の無限再試行を避ける。
                if not frames or frames[-1].position_ms <= position_ms:
                    context -= Fraction(1, 4)
                elif frames[0].position_ms >= position_ms:
                    context += max(Fraction(1, 4), Fraction(frames[0].position_ms - position_ms + 150, 1000))
                else:
                    break
                context = max(Fraction(-1, 4), context)
    finally:
        decoder.release()
    raise VideoClipEncodingError('FrameTimelineUnavailable')


async def DecodeClipWindow(
    source: anyio.Path, input_format: str, stream_index: int, seek: Fraction,
    origin: Fraction, duration: float, read_to_eof: bool,
) -> tuple[list[VideoClipFrame], Fraction]:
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
        *([] if read_to_eof else ['-t', str(PREVIEW_SECONDS)]), '-threads', '1', '-protocol_whitelist', 'file', '-f', input_format, '-i', str(source),
        '-map', f'0:{stream_index}', '-an', '-filter_threads', '1',
        '-vf', preview_filter,
        '-fps_mode', 'passthrough', '-frames:v', str(FRAME_LIMIT + 1), '-c:v', 'mjpeg', '-threads', '1', '-f', 'image2pipe', 'pipe:1',
    ], on_diagnostic=ReadFramePTS, binary_output=True)

    packets = images.split(b'\xff\xd9')
    if len(clocks) != 1 or packets.pop() != b'' or not (1 <= len(packets) <= len(stamps)):
        raise VideoClipEncodingError('FrameTimelineUnavailable')
    time_base = clocks.pop()
    frames: list[VideoClipFrame] = []
    for index, jpeg in enumerate(packets[:FRAME_LIMIT]):
        pts, frame_duration = stamps[index]
        frame_position_ms = round((pts * time_base - origin) * 1000)
        next_pts = stamps[index + 1][0] if index + 1 < len(stamps) else None
        at_end = (next_pts is None and read_to_eof and len(packets) <= FRAME_LIMIT
                  and abs(float(pts * time_base - origin) - duration) < 0.5)
        # 出力上限に達したフレームを録画末尾と誤認せず、EOF が確認できた場合だけ持続時間を使う。
        if at_end and frame_duration > 0:
            next_pts = pts + frame_duration
        if next_pts is not None and not 0 < (next_pts - pts) * time_base <= Fraction(1, 2):
            raise VideoClipEncodingError('FrameTimelineUnavailable')
        if not jpeg.startswith(b'\xff\xd8'):
            raise VideoClipEncodingError('FrameTimelineUnavailable')
        if not 0 <= frame_position_ms <= round(duration * 1000):
            continue
        frames.append(VideoClipFrame(
            first=seek == 0 and not frames, last=at_end,
            reference=uuid4().hex, pts=str(pts), next_pts=str(next_pts) if next_pts is not None else None,
            position_ms=frame_position_ms,
            end_ms=min(round(duration * 1000), round((next_pts * time_base - origin) * 1000)) if next_pts is not None else None,
            image=base64.b64encode(jpeg + b'\xff\xd9').decode('ascii'),
        ))
    return frames, time_base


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
