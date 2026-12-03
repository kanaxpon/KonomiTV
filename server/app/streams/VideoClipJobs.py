import asyncio
import hashlib
import ntpath
import re
import secrets
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import anyio

from app import logging
from app.constants import DATA_DIR, TEST_SUFFIX
from app.models.RecordedProgram import RecordedProgram
from app.schemas import VideoClip, VideoClipCreateRequest, VideoClipState
from app.streams.VideoClipEncodingTask import (
    DISK_RESERVE_BYTES,
    VideoClipEncodingError,
    VideoClipEncodingTask,
)


CLIP_DIR = DATA_DIR / f'video-clips{TEST_SUFFIX}'
DOWNLOAD_COOKIE = 'konomitv_clip_download'
DOWNLOAD_SECONDS = 300
RETENTION = timedelta(hours=24)


@dataclass
class VideoClipJob:
    clip: VideoClip
    owner_id: int
    task: asyncio.Task[None] | None = None
    started: bool = False
    readers: int = 0
    removing: bool = False
    download_token_hash: str | None = None
    download_expires_at: datetime | None = None

    @property
    def path(self) -> anyio.Path:
        # 録画スキャナーの対象外の拡張子を使い、添付名だけ .mp4 にする
        return anyio.Path(CLIP_DIR / f'{self.clip.id}.clip')

    def issueDownloadToken(self) -> str:
        token = secrets.token_urlsafe(32)
        self.download_token_hash = hashlib.sha256(token.encode()).hexdigest()
        self.download_expires_at = datetime.now(UTC) + timedelta(seconds=DOWNLOAD_SECONDS)
        return token

    def acceptsDownloadToken(self, token: str) -> bool:
        if self.removing or self.clip.state != 'Completed' or self.download_expires_at is None:
            return False
        now = datetime.now(UTC)
        if now >= self.download_expires_at or self.clip.expires_at is None or now >= self.clip.expires_at:
            return False
        digest = hashlib.sha256(token.encode()).hexdigest()
        return secrets.compare_digest(self.download_token_hash or '', digest)


def FormatClipFilename(program: RecordedProgram, request: VideoClipCreateRequest) -> str:
    """
    Args:
        program: 切り抜く録画番組。
        request: ダウンロード名と切り抜き範囲。
    Returns:
        str: Windows と Linux で保存可能な添付ファイル名。
    """

    def FormatPosition(milliseconds: int) -> str:
        seconds, fraction = divmod(milliseconds, 1000)
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f'{hours:02d}-{minutes:02d}-{seconds:02d}.{fraction:03d}'

    suffix = f'_{FormatPosition(request.start_position_ms)}-{FormatPosition(request.end_position_ms)}'
    name = request.filename or ''
    if name.lower().endswith('.mp4'):
        name = name[:-4]
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', name).strip(' .')
    if not name:
        title = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', program.title).strip(' .') or '録画番組'
        name = title.encode()[:175].decode(errors='ignore').rstrip(' .') + suffix
    name = name.encode()[:230].decode(errors='ignore').rstrip(' .')
    if ntpath.isreserved(name + '.mp4'):
        name = '_' + name
    return name + '.mp4'


class VideoClipJobs:
    """ 単一サーバープロセス内で切り抜きの実行枠と成果物を管理する。 """

    def __init__(self) -> None:
        """
        Returns:
            None
        """

        # ジョブ ID を所有者・ファイルと結びつける。最初の await までに実行枠を予約する
        self.jobs: dict[str, VideoClipJob] = {}
        self.active = False
        self.cleanup_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        """
        Returns:
            None
        """

        directory = anyio.Path(CLIP_DIR)
        await directory.mkdir(parents=True, exist_ok=True)
        await self.purge()
        self.cleanup_task = asyncio.create_task(self.cleanupLoop())

    async def stop(self) -> None:
        """
        Returns:
            None
        """

        if self.cleanup_task is not None:
            self.cleanup_task.cancel()
            await asyncio.gather(self.cleanup_task, return_exceptions=True)
            self.cleanup_task = None
        tasks = []
        for job in self.jobs.values():
            if job.task is not None and not job.task.done():
                self.cancel(job)
                tasks.append(job.task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def submit(
        self,
        program: RecordedProgram,
        source: anyio.Path,
        owner_id: int,
        request: VideoClipCreateRequest,
    ) -> VideoClipJob:
        """
        Args:
            program: 変換対象の録画番組。
            source: 録画設定で許可した入力ファイル。
            owner_id: 変換とダウンロードを行うユーザー ID。
            request: 切り抜き範囲・保存名・画質。
        Returns:
            VideoClipJob: 実行枠を確保したジョブ。
        """

        if self.active or len(self.jobs) >= 128:
            raise VideoClipEncodingError('Busy')
        self.active = True
        try:
            duration = (request.end_position_ms - request.start_position_ms) / 1000
            free = (await asyncio.to_thread(shutil.disk_usage, CLIP_DIR)).free
            if free < DISK_RESERVE_BYTES + VideoClipEncodingTask.estimateBytes(duration):
                raise VideoClipEncodingError('InsufficientStorage')
            clip = VideoClip(
                id=uuid4().hex,
                video_id=program.id,
                start_position_ms=request.start_position_ms,
                end_position_ms=request.end_position_ms,
                quality=request.quality,
                filename=FormatClipFilename(program, request),
            )
            job = VideoClipJob(clip, owner_id)
            self.jobs[clip.id] = job
            job.task = asyncio.create_task(self.run(job, program, source))
            return job
        except BaseException:
            self.active = False
            raise

    def cancel(self, job: VideoClipJob) -> None:
        """
        Args:
            job: 所有者が停止を要求したジョブ。
        Returns:
            None
        """

        if job.clip.state in ('Running', 'Finalizing'):
            job.clip.state = 'Cancelling'
            if job.started and job.task is not None:
                job.task.cancel()

    async def remove(self, job: VideoClipJob) -> bool:
        """
        Args:
            job: 削除対象の完了済みまたは終了済みジョブ。
        Returns:
            bool: ファイルの参照を解除してジョブを削除できたか。
        """

        if job.readers or job.removing:
            return False
        job.removing = True
        try:
            await job.path.unlink(missing_ok=True)
            self.jobs.pop(job.clip.id, None)
        finally:
            job.removing = False
        return True

    async def run(self, job: VideoClipJob, program: RecordedProgram, source: anyio.Path) -> None:
        """
        Args:
            job: 進捗と公開時刻を保持するジョブ。
            program: 対象録画。
            source: 検証済みの入力パス。
        Returns:
            None
        """

        job.started = True
        temporary = job.path.with_suffix('.part')
        terminal_state: VideoClipState = 'Failed'
        try:
            if job.clip.state == 'Cancelling':
                raise asyncio.CancelledError
            if await source.resolve(strict=True) != source or not await source.is_file():
                raise VideoClipEncodingError('InputUnavailable')
            task = VideoClipEncodingTask(program, Path(source), Path(temporary), job.clip)
            async with asyncio.timeout(max(180, (job.clip.end_position_ms - job.clip.start_position_ms) / 100)):
                await task.run()
            # 非同期ファイル移動とキャンセルが重なった場合も、finally で未公開の成果物を回収する
            await temporary.replace(job.path)
            terminal_state = 'Completed'
            job.clip.processed_ms = job.clip.end_position_ms - job.clip.start_position_ms
        except asyncio.CancelledError:
            terminal_state = 'Cancelled'
        except VideoClipEncodingError as error:
            job.clip.error_code = str(error)
        except TimeoutError:
            job.clip.error_code = 'TimedOut'
        except Exception as error:
            job.clip.error_code = 'EncodeFailed'
            logging.error(f'[VideoClipJobs] Clip encoding failed. [clip_id: {job.clip.id}]', exc_info=error)
        finally:
            # 端末に終了状態を返す前に作業ファイルを回収し、次のジョブを開始できる状態にする
            job.started = False
            try:
                if terminal_state != 'Completed':
                    await temporary.unlink(missing_ok=True)
                    await job.path.unlink(missing_ok=True)
            except OSError as error:
                logging.warning(f'[VideoClipJobs] Could not remove partial output. [clip_id: {job.clip.id}]', exc_info=error)
            finally:
                job.clip.expires_at = datetime.now(UTC) + RETENTION
                job.clip.state = terminal_state
                self.active = False

    async def purge(self) -> None:
        """
        Returns:
            None
        """

        now = datetime.now(UTC)
        for job in list(self.jobs.values()):
            if job.clip.expires_at is not None and now >= job.clip.expires_at:
                try:
                    await self.remove(job)
                except OSError as error:
                    logging.warning(f'[VideoClipJobs] Could not remove expired output. [clip_id: {job.clip.id}]', exc_info=error)

        # ジョブに紐づかない専用ファイルは再起動前に作成されたもの。現在の処理と同じ ID は保持する
        async for path in anyio.Path(CLIP_DIR).iterdir():
            match = re.fullmatch(r'([0-9a-f]{32})\.(?:clip|part)', path.name)
            if match is None:
                continue
            job = self.jobs.get(match[1])
            if job is not None:
                if job.clip.state not in ('Cancelled', 'Failed'):
                    continue
                if path.suffix == '.clip' and job.removing:
                    continue
            try:
                await path.unlink(missing_ok=True)
            except OSError as error:
                logging.warning('[VideoClipJobs] Could not remove stale output.', exc_info=error)

    async def cleanupLoop(self) -> None:
        """
        Returns:
            None
        """

        while True:
            await asyncio.sleep(60)
            try:
                await self.purge()
            except OSError as error:
                logging.warning('[VideoClipJobs] Failed to scan clip output directory.', exc_info=error)


VIDEO_CLIP_JOBS = VideoClipJobs()
