import asyncio
import math
from typing import cast

import anyio
import cv2
import numpy as np
from numpy.typing import NDArray

from app.constants import LIBRARY_PATH, THUMBNAILS_DIR
from app.metadata.ThumbnailGenerator import ThumbnailGenerator
from app.models.RecordedProgram import RecordedProgram
from app.schemas import ThumbnailTileInfo, VideoClip
from app.streams.VideoClipEncodingTask import (
    VideoClipEncodingError,
    VideoClipEncodingTask,
)


async def GenerateClipThumbnail(
    clip: VideoClip, source_hash: str | None, media: anyio.Path,
) -> bytes:
    """ 元録画の候補タイルを優先し、利用できないときは完成済み MP4 から少数のコマを取得する。 """

    scorer = ThumbnailGenerator(media, 'MPEG-4', '', (clip.duration_ms or 0) / 1000, [])
    if source_hash is not None:
        program = await RecordedProgram.filter(id=clip.video_id).select_related('recorded_video').first()
        if program is not None and program.recorded_video.file_hash == source_hash:
            info = program.recorded_video.thumbnail_info
            if info is not None:
                tile = THUMBNAILS_DIR / f'{source_hash}_tile.webp'
                image = await asyncio.to_thread(ExtractClipTile, str(tile), info['tile'], clip, scorer)
                if image is not None:
                    return await asyncio.to_thread(EncodeThumbnail, image)

    duration = (clip.duration_ms or clip.end_position_ms - clip.start_position_ms) / 1000
    frames: list[NDArray[np.uint8]] = []
    # 非常に短い動画は先頭の 1 コマだけで十分。長い動画も最大 3 か所だけを入力シークする。
    positions = (0.0,) if duration < 0.5 else (duration * 0.5, duration * 0.2, duration * 0.8)
    for position in positions:
        try:
            async with asyncio.timeout(8):
                jpeg = await VideoClipEncodingTask.runProcess(LIBRARY_PATH['FFmpeg'], [
                    '-nostdin', '-v', 'error', '-threads', '1', '-ss', str(position), '-i', str(media),
                    '-map', '0:v:0', '-frames:v', '1', '-an', '-vf',
                    'scale=320:180:force_original_aspect_ratio=decrease:reset_sar=1,pad=320:180:(ow-iw)/2:(oh-ih)/2',
                    '-threads', '1', '-c:v', 'mjpeg', '-f', 'image2pipe', 'pipe:1',
                ], binary_output=True)
            if jpeg:
                image = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
                if image is not None:
                    frames.append(cast(NDArray[np.uint8], image))
        except (TimeoutError, VideoClipEncodingError):
            continue
    if not frames:
        raise ValueError('No clip thumbnail frames.')
    return await asyncio.to_thread(EncodeThumbnail, max(frames, key=scorer.scoreVisualCandidate))


def ExtractClipTile(
    path: str, info: ThumbnailTileInfo, clip: VideoClip, scorer: ThumbnailGenerator,
) -> NDArray[np.uint8] | None:
    interval = info['interval_sec']
    width, height = info['tile_width'], info['tile_height']
    columns, rows = info['column_count'], info['row_count']
    if (not math.isfinite(interval) or interval <= 0 or min(width, height, columns, rows) < 1
            or width * columns != info['image_width'] or height * rows != info['image_height']
            or width * columns * height * rows > 50_000_000):
        return None
    # タイルの時刻は抽出の要求時刻。境界付近はシーク後のフレームが範囲を外れるおそれがあるため MP4 を使う。
    first = max(0, math.ceil((clip.start_position_ms / 1000 + 0.5) / interval))
    stop = min(info['total_tiles'], columns * rows, math.ceil((clip.end_position_ms / 1000 - 0.5) / interval))
    if first >= stop:
        return None
    tile = cv2.imread(path, cv2.IMREAD_COLOR)
    if tile is None or tile.shape[:2] != (height * rows, width * columns):
        return None
    tile = cast(NDArray[np.uint8], tile)
    stride = math.ceil((stop - first) / 8)
    best: NDArray[np.uint8] | None = None
    best_score = -math.inf
    for index in range(first, stop, stride):
        row, column = divmod(index, columns)
        image = tile[row * height:(row + 1) * height, column * width:(column + 1) * width]
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if np.percentile(gray, 90) < 24 or np.std(gray) < 8:
            continue
        score = scorer.scoreVisualCandidate(image)
        if score > best_score:
            best, best_score = image, score
    if best is None:
        return None
    return cast(NDArray[np.uint8], cv2.resize(best, (320, 180), interpolation=cv2.INTER_AREA))


def EncodeThumbnail(image: NDArray[np.uint8]) -> bytes:
    success, encoded = cv2.imencode('.webp', image, [cv2.IMWRITE_WEBP_QUALITY, 80])
    if not success:
        raise ValueError('Could not encode clip thumbnail.')
    return encoded.tobytes()
