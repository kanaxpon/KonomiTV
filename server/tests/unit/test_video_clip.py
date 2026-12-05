import asyncio
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from unittest.mock import Mock
from uuid import uuid4

import anyio
import pytest

from app.constants import LIBRARY_PATH
from app.models.RecordedProgram import RecordedProgram
from app.schemas import VideoClip, VideoClipCreateRequest
from app.streams import VideoClipJobs
from app.streams.VideoClipEncodingTask import (
    ClipMediaInfo,
    VideoClipEncodingError,
    VideoClipEncodingTask,
)
from app.streams.VideoClipFrames import GetClipFrames, ResolveClipFrame


@pytest.mark.parametrize(('container_format', 'dual_mono', 'empty_audio_pid'), [
    ('MPEG-TS', False, False), ('MPEG-4', False, False), ('MPEG-TS', True, False), ('MPEG-TS', False, True),
])
async def test_clip_preserves_requested_frames_and_audio(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    container_format: Literal['MPEG-TS', 'MPEG-4'],
    dual_mono: bool,
    empty_audio_pid: bool,
) -> None:
    """ キーフレーム間の範囲を切り出し、指定した映像と音声トラックが得られることを確認する。 """

    for binary, executable in (('FFmpeg', 'ffmpeg'), ('FFprobe', 'ffprobe')):
        if not Path(LIBRARY_PATH[binary]).is_file():
            fallback = shutil.which(executable)
            if fallback is None:
                pytest.skip(f'{binary} is not available')
            monkeypatch.setitem(LIBRARY_PATH, binary, fallback)

    # 映像は12秒ずつの赤・緑・青。2トラックと、左右で異なるデュアルモノ素材を用意する
    filters = '[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]'
    audio_mapping = ['-map', '3:a', '-map', '4:a']
    if dual_mono:
        filters += ';[3:a][4:a]join=inputs=2:channel_layout=stereo[a]'
        audio_mapping = ['-map', '[a]']
    source = tmp_path / ('source.ts' if container_format == 'MPEG-TS' else 'source.mp4')
    await asyncio.to_thread(
        subprocess.run,
        [
            LIBRARY_PATH['FFmpeg'], '-v', 'error', '-filter_complex_threads', '1',
            '-f', 'lavfi', '-i', 'color=red:s=64x64:r=25:d=12',
            '-f', 'lavfi', '-i', 'color=green:s=64x64:r=25:d=12',
            '-f', 'lavfi', '-i', 'color=blue:s=64x64:r=25:d=12',
            '-f', 'lavfi', '-i', 'sine=440:sample_rate=48000:d=36',
            '-f', 'lavfi', '-i', 'sine=880:sample_rate=48000:d=36',
            '-filter_complex', filters, '-map', '[v]', *audio_mapping,
            '-c:v', 'libx264', '-threads', '1', '-g', '150',
            '-sc_threshold', '0', '-c:a', 'aac', str(source),
        ],
        check=True,
    )
    program = Mock(spec=RecordedProgram, channel=None, primary_audio_type='2/0モード (ステレオ)')
    if dual_mono:
        program.primary_audio_type = '1/0+1/0モード(デュアルモノ)'
    program.recorded_video.container_format = container_format
    target = tmp_path / 'result.part'
    clip = VideoClip(
        id=uuid4().hex, video_id=1, start_position_ms=14240, end_position_ms=15760, quality='Standard', filename='test.mp4',
    )
    task = VideoClipEncodingTask(program, source, target, clip)
    if empty_audio_pid:
        probe = task.probe

        async def ProbeWithEmptyAudioPID(path: Path, file_format: str) -> ClipMediaInfo:
            result = await probe(path, file_format)
            if file_format == 'mpegts':
                # 区間内で検出できる副音声に加え、PMT にだけ存在する別の PID も再現する
                streams = result.setdefault('streams', [])
                [stream for stream in streams if stream['codec_type'] == 'audio'][-1]['channels'] = 0
                streams.append({'index': 99, 'codec_type': 'audio', 'codec_name': 'aac', 'channels': 0})
            return result

        monkeypatch.setattr(task, 'probe', ProbeWithEmptyAudioPID)
    await task.run()
    media = await task.probe(target, 'mov')
    assert [stream.get('codec_name') for stream in media.get('streams', [])] == ['h264', 'aac', 'aac']
    assert abs(float(media['format']['duration']) - 1.52) < 0.05
    assert all(abs(float(stream.get('start_time', 'nan'))) < 0.05 for stream in media.get('streams', []))

    # 先頭と末尾を含む全フレームの中央画素を検査する
    frames = await asyncio.to_thread(
        subprocess.check_output,
        [LIBRARY_PATH['FFmpeg'], '-v', 'error', '-threads', '1', '-i', str(target), '-map', '0:v:0',
         '-vf', 'crop=2:2:30:30', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'],
    )
    assert len(frames) == 38 * 12
    if dual_mono:
        # 左右の入力が個別のモノラル音声となり、内容も異なることを確認する
        audio = []
        for index in range(2):
            audio.append(await asyncio.to_thread(
                subprocess.check_output,
                [LIBRARY_PATH['FFmpeg'], '-v', 'error', '-i', str(target), '-map', f'0:a:{index}',
                 '-t', '0.2', '-c:a', 'pcm_s16le', '-f', 's16le', '-'],
            ))
        assert len(audio[0]) == len(audio[1]) == 19200
        assert audio[0] != audio[1]
    assert all(frames[offset + 1] > 100 and frames[offset] < 12 and frames[offset + 2] < 12
               for offset in range(0, len(frames), 3))


    if container_format == 'MPEG-4':
        # 同じフレームを両端に指定すると、そのフレームを1枚だけ出力する。
        program.id = 1
        program.recorded_video.duration = 36
        program.recorded_video.video_frame_rate = 25
        path = anyio.Path(source)
        window = await GetClipFrames(program, path, 1, 14240)
        chosen = next(frame for frame in window if frame.position_ms == 14240)
        assert chosen.end_ms == 14280
        assert await GetClipFrames(program, path, 1, 14240) == window
        assert not any(frame.first or frame.last for frame in window)
        before = window[0]
        backward = await GetClipFrames(program, path, 1, before.position_ms, -1, before.pts)
        index = next(i for i, frame in enumerate(backward) if frame.pts == before.pts)
        assert index > 0 and backward[index - 1].end_ms == before.position_ms
        after = window[-1]
        forward = await GetClipFrames(program, path, 1, after.position_ms, 1, after.pts)
        index = next(i for i, frame in enumerate(forward) if frame.pts == after.pts)
        assert forward[index + 1].position_ms == after.end_ms
        first = await GetClipFrames(program, path, 1, 0, -1)
        last = await GetClipFrames(program, path, 1, 36000, 1)
        assert first[0].first and first[0].position_ms == 0
        assert last[-1].last and last[-1].position_ms == 35960
        with pytest.raises(VideoClipEncodingError, match='FrameReferenceExpired'):
            await ResolveClipFrame(chosen.reference, program, path, 2, 14240, False)
        frame_start = await ResolveClipFrame(chosen.reference, program, path, 1, 14240, False)
        frame_end = await ResolveClipFrame(chosen.reference, program, path, 1, 14280, True)
        exact = clip.model_copy(update={'start_position_ms': 14240, 'end_position_ms': 14280})
        single = tmp_path / 'single.part'
        await VideoClipEncodingTask(program, source, single, exact, frame_start, frame_end).run()
        output = await asyncio.to_thread(subprocess.check_output, [
            LIBRARY_PATH['FFmpeg'], '-v', 'error', '-threads', '1', '-i', str(single), '-map', '0:v:0',
            '-vf', 'crop=2:2:30:30', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-',
        ])
        assert len(output) == 12
        assert all(output[i + 1] > 100 and output[i] < 12 and output[i + 2] < 12 for i in range(0, len(output), 3))


def test_clip_download_name_and_token() -> None:
    """ 添付名の正規化と、異なるトークンでのアクセス拒否を確認する。 """

    program = RecordedProgram(id=1, title='テスト/番組')
    request = VideoClipCreateRequest(start_position_ms=1000, end_position_ms=2200)
    filename = VideoClipJobs.FormatClipFilename(program, request)
    assert filename == 'テスト_番組_00-00-01.000-00-00-02.200.mp4'
    request.filename = 'CON.mp4'
    assert VideoClipJobs.FormatClipFilename(program, request) == '_CON.mp4'
    clip = VideoClip(
        id=uuid4().hex, video_id=1, start_position_ms=1000, end_position_ms=2200, quality='Standard', filename=filename,
        state='Completed',
    )
    clip.expires_at = datetime.now(UTC) + VideoClipJobs.RETENTION
    job = VideoClipJobs.VideoClipJob(clip, 1)
    token = job.issueDownloadToken()
    assert job.acceptsDownloadToken(token)
    assert not job.acceptsDownloadToken(job.issueDownloadToken() + 'invalid')
    assert not job.acceptsDownloadToken(token)


async def test_clip_startup_removes_only_managed_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ ジョブ情報が失われた再起動時に、切り抜き用ファイルだけを回収する。 """

    monkeypatch.setattr(VideoClipJobs, 'CLIP_DIR', tmp_path)
    stale = tmp_path / f'{uuid4().hex}.part'
    unrelated = tmp_path / 'existing.mp4'
    stale.touch()
    unrelated.touch()
    manager = VideoClipJobs.VideoClipJobs()
    await manager.start()
    try:
        assert not stale.exists()
        assert unrelated.exists()
    finally:
        await manager.stop()


async def test_clip_completed_metadata_survives_restart_and_expiry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ 完成済みの出力を復元し、転送中は期限切れを回収しない。 """

    monkeypatch.setattr(VideoClipJobs, 'CLIP_DIR', tmp_path)
    clip = VideoClip(
        id=uuid4().hex, video_id=1, start_position_ms=0, end_position_ms=1000,
        quality='Standard', filename='test.mp4', state='Completed',
        program_title='録画番組', completed_at=datetime.now(UTC), duration_ms=1000, file_size=5,
        expires_at=datetime.now(UTC) + VideoClipJobs.RETENTION,
    )
    original = VideoClipJobs.VideoClipJob(clip, 123)
    await original.path.write_bytes(b'video')
    await original.thumbnail_path.write_bytes(b'thumbnail')
    await original.metadata_path.write_text(VideoClipJobs.StoredVideoClip(owner_id=123, clip=clip).model_dump_json())
    manager = VideoClipJobs.VideoClipJobs()
    await manager.start()
    try:
        restored = manager.jobs[clip.id]
        assert restored.owner_id == 123
        assert restored.clip == clip.model_copy(update={'custom_filename': True})
        restored.readers = 1
        restored.clip.expires_at = datetime.now(UTC)
        await manager.purge()
        assert await restored.path.is_file() and await restored.metadata_path.is_file()
        assert await restored.thumbnail_path.is_file()
        restored.readers = 0
        await manager.purge()
        assert not await restored.path.exists() and not await restored.metadata_path.exists()
        assert not await restored.thumbnail_path.exists()
        assert clip.id not in manager.jobs
    finally:
        await manager.stop()


async def test_clip_thumbnail_is_generated_once_and_reused_from_disk(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ 同時取得でも一度だけ生成し、完了後はディスク上の画像を返す。 """

    monkeypatch.setattr(VideoClipJobs, 'CLIP_DIR', tmp_path)
    clip = VideoClip(
        id=uuid4().hex, video_id=1, start_position_ms=0, end_position_ms=1000,
        quality='Standard', filename='test.mp4', state='Completed',
    )
    job = VideoClipJobs.VideoClipJob(clip, 123)
    manager = VideoClipJobs.VideoClipJobs()
    calls = 0

    async def GenerateThumbnail(*_args: object) -> bytes:
        nonlocal calls
        calls += 1
        await anyio.sleep(0)
        return b'thumbnail'

    monkeypatch.setattr(VideoClipJobs, 'GenerateClipThumbnail', GenerateThumbnail)
    assert await asyncio.gather(manager.thumbnail(job), manager.thumbnail(job)) == [b'thumbnail'] * 2
    assert calls == 1 and job.readers == 0
    assert job.thumbnail_task is not None and job.thumbnail_task.result() is True
    await job.thumbnail_path.write_bytes(b'cached')
    assert await manager.thumbnail(job) == b'cached'
    assert calls == 1
