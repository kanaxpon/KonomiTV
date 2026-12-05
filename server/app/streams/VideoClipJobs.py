import asyncio
import hashlib
import ntpath
import re
import secrets
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

import anyio
from pydantic import BaseModel, ValidationError

from app import logging
from app.config import Config
from app.constants import DATA_DIR, TEST_SUFFIX
from app.models.RecordedProgram import RecordedProgram
from app.schemas import VideoClip, VideoClipCreateRequest, VideoClipState
from app.streams.VideoClipEncodingTask import (
    DISK_RESERVE_BYTES,
    VideoClipEncodingError,
    VideoClipEncodingTask,
)
from app.streams.VideoClipThumbnail import GenerateClipThumbnail


CLIP_DIR = DATA_DIR / f'video-clips{TEST_SUFFIX}'
DOWNLOAD_COOKIE = 'konomitv_clip_download'
PLAYBACK_COOKIE = 'konomitv_clip_playback'
DOWNLOAD_SECONDS = 300
RETENTION = timedelta(hours=24)
MAX_CLIP_STORAGE_BYTES = 64 * 1024**3


class StoredVideoClip(BaseModel):
    owner_id: int
    clip: VideoClip
    source_hash: str | None = None


@dataclass
class VideoClipJob:
    clip: VideoClip
    owner_id: int
    frame_start: tuple[int, Fraction] | None = None
    frame_end: tuple[int, Fraction] | None = None
    task: asyncio.Task[None] | None = None
    started: bool = False
    readers: int = 0
    removing: bool = False
    source_hash: str | None = None
    thumbnail_task: asyncio.Task[bool] | None = None
    playback_token_hash: str | None = None
    download_token_hash: str | None = None
    download_expires_at: datetime | None = None

    @property
    def path(self) -> anyio.Path:
        # 録画スキャナーの対象外の拡張子を使い、添付名だけ .mp4 にする
        return anyio.Path(CLIP_DIR / f'{self.clip.id}.clip')

    @property
    def metadata_path(self) -> anyio.Path:
        return self.path.with_suffix('.json')

    @property
    def thumbnail_path(self) -> anyio.Path:
        return self.path.with_suffix('.webp')

    def issuePlaybackToken(self) -> str:
        token = secrets.token_urlsafe(32)
        self.playback_token_hash = hashlib.sha256(token.encode()).hexdigest()
        return token

    def acceptsPlaybackToken(self, token: str) -> bool:
        return (
            not self.removing and self.clip.state == 'Completed' and self.clip.expires_at is not None
            and datetime.now(UTC) < self.clip.expires_at
            and secrets.compare_digest(self.playback_token_hash or '', hashlib.sha256(token.encode()).hexdigest())
        )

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


def FormatClipFilename(program: RecordedProgram | str, request: VideoClipCreateRequest) -> str:
    """
    Args:
        program: 切り抜く録画番組、または保存済みの番組名。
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
        program_title = program if isinstance(program, str) else program.title
        title = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', program_title).strip(' .') or '録画番組'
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
        self.thumbnail_slot = asyncio.Semaphore(1)
        self.cleanup_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        """
        Returns:
            None
        """

        directory = anyio.Path(CLIP_DIR)
        await directory.mkdir(parents=True, exist_ok=True)
        # 完了済みのメタデータだけを復元する。異常終了で残った部分出力は後続の整理で回収する
        async for metadata_path in directory.glob('*.json'):
            clip_id = metadata_path.stem
            if re.fullmatch(r'[0-9a-f]{32}', clip_id) is None or await metadata_path.is_symlink():
                continue
            try:
                stored = StoredVideoClip.model_validate_json(await metadata_path.read_bytes())
                clip = stored.clip
                if (clip.id != clip_id or clip.state != 'Completed' or clip.completed_at is None
                        or clip.expires_at is None or clip.file_size is None
                        or clip.expires_at.tzinfo is None or clip.completed_at.tzinfo is None):
                    continue
                if clip.custom_filename is None:
                    request = VideoClipCreateRequest(
                        start_position_ms=clip.start_position_ms, end_position_ms=clip.end_position_ms, quality=clip.quality,
                    )
                    clip.custom_filename = clip.filename != FormatClipFilename(clip.program_title, request)
                job = VideoClipJob(clip, stored.owner_id, source_hash=stored.source_hash)
                if await job.path.is_symlink() or not await job.path.is_file():
                    continue
                if (await job.path.stat()).st_size != clip.file_size:
                    continue
                self.jobs[clip_id] = job
            except (OSError, ValidationError) as error:
                logging.warning('[VideoClipJobs] Failed to restore clip metadata.', exc_info=error)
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
        thumbnail_tasks = [job.thumbnail_task for job in self.jobs.values() if job.thumbnail_task is not None]
        for thumbnail_task in thumbnail_tasks:
            thumbnail_task.cancel()
        if thumbnail_tasks:
            await asyncio.gather(*thumbnail_tasks, return_exceptions=True)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def submit(
        self,
        program: RecordedProgram,
        source: anyio.Path,
        owner_id: int,
        request: VideoClipCreateRequest,
        frame_start: tuple[int, Fraction] | None = None,
        frame_end: tuple[int, Fraction] | None = None,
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
            estimate = VideoClipEncodingTask.estimateBytes(duration)
            stored_size = sum(job.clip.file_size or 0 for job in self.jobs.values() if job.clip.state == 'Completed')
            if free < DISK_RESERVE_BYTES + estimate or stored_size + estimate > MAX_CLIP_STORAGE_BYTES:
                raise VideoClipEncodingError('InsufficientStorage')
            filename = FormatClipFilename(program, request)
            clip = VideoClip(
                id=uuid4().hex,
                video_id=program.id,
                start_position_ms=request.start_position_ms,
                end_position_ms=request.end_position_ms,
                quality=request.quality,
                filename=filename,
                program_title=program.title,
                custom_filename=filename != FormatClipFilename(
                    program, request.model_copy(update={'filename': None})),
                created_at=datetime.now(UTC),
            )
            job = VideoClipJob(clip, owner_id, frame_start, frame_end, source_hash=program.recorded_video.file_hash)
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
            await job.metadata_path.unlink(missing_ok=True)
            await job.thumbnail_path.unlink(missing_ok=True)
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
        temporary_metadata = job.metadata_path.with_suffix('.json.tmp')
        terminal_state: VideoClipState = 'Failed'
        try:
            if job.clip.state == 'Cancelling':
                raise asyncio.CancelledError
            if await source.resolve(strict=True) != source or not await source.is_file():
                raise VideoClipEncodingError('InputUnavailable')
            task = VideoClipEncodingTask(program, Path(source), Path(temporary), job.clip, job.frame_start, job.frame_end)
            async with asyncio.timeout(max(180, (job.clip.end_position_ms - job.clip.start_position_ms) / 100)):
                await task.run()
            # 非同期ファイル移動とキャンセルが重なった場合も、finally で未公開の成果物を回収する
            await temporary.replace(job.path)
            completed_at = datetime.now(UTC)
            completed = job.clip.model_copy(update={
                'state': 'Completed',
                'completed_at': completed_at,
                'expires_at': completed_at + timedelta(hours=Config().video.clip_retention_hours),
                'file_size': (await job.path.stat()).st_size,
                'processed_ms': job.clip.end_position_ms - job.clip.start_position_ms,
            })
            # 完成ファイルと検証済みの管理情報がそろった時点で公開する
            await temporary_metadata.write_text(StoredVideoClip(owner_id=job.owner_id, clip=completed, source_hash=job.source_hash).model_dump_json(), encoding='utf-8')
            await temporary_metadata.replace(job.metadata_path)
            job.clip = completed
            terminal_state = 'Completed'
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
                    await temporary_metadata.unlink(missing_ok=True)
                    await job.metadata_path.unlink(missing_ok=True)
            except OSError as error:
                logging.warning(f'[VideoClipJobs] Could not remove partial output. [clip_id: {job.clip.id}]', exc_info=error)
            finally:
                if terminal_state != 'Completed':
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
            match = re.fullmatch(r'([0-9a-f]{32})\.(?:clip|part|json(?:\.tmp)?|webp(?:\.tmp)?)', path.name)
            if match is None:
                continue
            job = self.jobs.get(match[1])
            if job is not None:
                stale_thumbnail = path.name.endswith('.webp.tmp') and job.thumbnail_task is None
                if not stale_thumbnail and job.clip.state not in ('Cancelled', 'Failed'):
                    continue
                if path.suffix == '.clip' and job.removing:
                    continue
            try:
                await path.unlink(missing_ok=True)
            except OSError as error:
                logging.warning('[VideoClipJobs] Could not remove stale output.', exc_info=error)

    async def thumbnail(self, job: VideoClipJob) -> bytes | None:
        """ 遅延生成をジョブごとに一度行い、同時リクエストは同じ生成処理を待つ。 """
        job.readers += 1
        try:
            if await job.thumbnail_path.is_file():
                return await job.thumbnail_path.read_bytes()
            if job.thumbnail_task is None:
                job.readers += 1
                job.thumbnail_task = asyncio.create_task(self.generateThumbnail(job))
            if await asyncio.shield(job.thumbnail_task):
                return await job.thumbnail_path.read_bytes()
            return None
        finally:
            job.readers -= 1

    async def generateThumbnail(self, job: VideoClipJob) -> bool:
        """ 同時デコードを抑え、完了したタスクには画像データを残さない。 """
        temporary = job.thumbnail_path.with_suffix('.webp.tmp')
        try:
            async with self.thumbnail_slot:
                image = await GenerateClipThumbnail(job.clip, job.source_hash, job.path)
                await temporary.write_bytes(image)
                await temporary.replace(job.thumbnail_path)
                return True
        except Exception as error:
            logging.warning(f'[VideoClipJobs] Could not generate thumbnail. [clip_id: {job.clip.id}]', exc_info=error)
            return False
        finally:
            try:
                await temporary.unlink(missing_ok=True)
            finally:
                job.readers -= 1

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
