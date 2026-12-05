import asyncio
import json
import os
import shutil
from collections.abc import Awaitable, Callable
from fractions import Fraction
from pathlib import Path
from typing import NotRequired, TypedDict, cast

import anyio

from app import logging
from app.config import Config
from app.constants import LIBRARY_PATH
from app.models.RecordedProgram import RecordedProgram
from app.schemas import VideoClip


# 通常の録画再生とリソースを共有するため、最大ビットレートと最低空き容量に上限・下限を設ける
VIDEO_MAX_RATE = 40_000_000
DISK_RESERVE_BYTES = 512 * 1024**2
# 映像・音声をデコードしてから切るために開始点より少し前から読み込む
PREROLL_SECONDS = 10
CLIP_DEINTERLACE = 'yadif=mode=send_frame:parity=auto:deint=interlaced'


class ClipMediaStream(TypedDict):
    index: int
    codec_type: str
    codec_name: NotRequired[str]
    pix_fmt: NotRequired[str]
    channels: NotRequired[int]
    start_time: NotRequired[str]
    duration: NotRequired[str]


class ClipMediaFrame(TypedDict):
    stream_index: int
    best_effort_timestamp_time: NotRequired[str]
    channels: NotRequired[int]


class ClipMediaProgram(TypedDict):
    program_id: int
    streams: list[ClipMediaStream]


class ClipMediaInfo(TypedDict):
    streams: NotRequired[list[ClipMediaStream]]
    programs: NotRequired[list[ClipMediaProgram]]
    format: dict[str, str]


class VideoClipEncodingError(Exception):
    """ 切り抜き API で扱う変換エラー。 """


class VideoClipEncodingTask:
    """ 録画の指定区間を一時 MP4 に変換する。 """

    def __init__(self, program: RecordedProgram, source: Path, output: Path, clip: VideoClip,
                 frame_start: tuple[int, Fraction] | None = None, frame_end: tuple[int, Fraction] | None = None) -> None:
        """
        Args:
            program: 録画メタデータ。入力の放送サービスと音声の選択に使う。
            source: 録画ルート配下で実ファイルへ解決済みの入力パス。
            output: ジョブ専用の一時出力パス。
            clip: ジョブの進捗と使用エンコーダーを保持する API モデル。
            frame_start: 指定された最初の映像 PTS とその時間基準。
            frame_end: 出力に含める最後の映像の次にあたる PTS と時間基準。
        Returns:
            None
        """

        # 実行中に参照する録画情報と変換先を保持する
        self.program = program
        self.source = source
        self.output = output
        self.clip = clip
        self.frame_start = frame_start
        self.frame_end = frame_end

    @staticmethod
    async def probeSource(
        program: RecordedProgram, source: Path,
        probe: Callable[[Path, str], Awaitable[ClipMediaInfo]] | None = None,
    ) -> tuple[str, ClipMediaInfo, list[ClipMediaStream]]:
        """ 切り抜きプレビューと書き出しが同じ録画サービスを選ぶ。 """
        # プローブ結果から、対象 TS サービスに対応する映像・音声のストリーム番号を確定する
        input_format = 'mpegts' if program.recorded_video.container_format == 'MPEG-TS' else 'mov'
        info = await (probe or VideoClipEncodingTask.probe)(source, input_format)
        streams = info.get('streams', [])
        if program.recorded_video.container_format == 'MPEG-TS' and program.channel is not None:
            service_id = program.channel.service_id
            for service in info.get('programs', []):
                if service.get('program_id') == service_id:
                    streams = service.get('streams', [])
                    break
            else:
                if len(info.get('programs', [])) > 1:
                    raise VideoClipEncodingError('InputServiceUnavailable')
        elif program.recorded_video.container_format == 'MPEG-TS' and len(info.get('programs', [])) > 1:
            raise VideoClipEncodingError('InputServiceUnavailable')
        return input_format, info, streams

    async def run(self) -> None:
        """
        変換して一時出力の映像・音声と長さを検査する。

        Returns:
            None
        """

        input_format, info, streams = await self.probeSource(self.program, self.source, self.probe)
        video = next((stream for stream in streams if stream['codec_type'] == 'video'), None)
        audio = [stream for stream in streams if stream['codec_type'] == 'audio']
        if video is None or not audio:
            raise VideoClipEncodingError('InputStreamsUnavailable')

        # MPEG-TS では映像・音声で開始 PTS が異なり得る。録画再生に合わせ、映像先頭を時刻の基準にする
        start_seconds = self.clip.start_position_ms / 1000
        duration = (self.clip.end_position_ms - self.clip.start_position_ms) / 1000
        video_filters = [CLIP_DEINTERLACE]
        if input_format == 'mpegts':
            format_start = float(info['format'].get('start_time', '0'))
            start_seconds += float(video.get('start_time', str(format_start))) - format_start
            if any(stream.get('channels', 0) == 0 for stream in audio):
                # PMT にだけ存在する副音声と、録画の途中から有効になる副音声を区別する
                frames = await self.probeFrames('a', f'{format_start + start_seconds:.6f}%+{min(duration + 1, 4):.6f}')
                decoded = {frame['stream_index']: frame.get('channels', 0) for frame in frames if frame.get('channels', 0) > 0}
                for stream in audio:
                    if stream.get('channels', 0) == 0 and stream['index'] in decoded:
                        stream['channels'] = decoded[stream['index']]
                audio = [stream for stream in audio if stream.get('channels', 0) > 0]
                if not audio:
                    raise VideoClipEncodingError('InputStreamsUnavailable')
            if start_seconds < 1 and self.frame_start is None and self.frame_end is None:
                # 録画先頭が GOP の途中なら、デコードできる最初の映像まで黒画面で補い音声と時間軸を維持する
                frames = await self.probeFrames(str(video['index']), '%+2')
                if frames and 'best_effort_timestamp_time' in frames[0]:
                    first_frame = float(frames[0]['best_effort_timestamp_time']) - format_start
                    if start_seconds < first_frame <= 1:
                        video_filters += ['setpts=PTS-STARTPTS', f'tpad=start_duration={first_frame:.6f}']
        seek_seconds = max(0.0, start_seconds - PREROLL_SECONDS)
        trim_seconds = max(0.0, start_seconds - seek_seconds)

        arguments = ['-fflags', '+genpts', '-threads', '2']
        precise = self.frame_start is not None or self.frame_end is not None
        format_start = float(info['format'].get('start_time', '0'))
        absolute_start = start_seconds + format_start
        absolute_end = absolute_start + duration
        if self.frame_start is not None:
            absolute_start = float(self.frame_start[0] * self.frame_start[1])
        if self.frame_end is not None:
            absolute_end = float(self.frame_end[0] * self.frame_end[1])

        if precise:
            # 同じ PTS 原点で映像と全音声を切り、映像の指定境界は整数 tick で比較する
            duration = absolute_end - absolute_start
            arguments += ['-copyts', '-noaccurate_seek']
            start_filter = f'start={absolute_start:.9f}'
            end_filter = f'end={absolute_end:.9f}'
            if self.frame_start is not None:
                start_filter = f'start_pts={self.frame_start[0]}'
            if self.frame_end is not None:
                end_filter = f'end_pts={self.frame_end[0]}'
            origin = str(self.frame_start[0]) if self.frame_start is not None else f'{absolute_start:.12f}/TB'
            video_filters += [f'trim={start_filter}:{end_filter}', f'setpts=PTS-{origin}']

        if seek_seconds > 0:
            arguments += ['-ss', f'{seek_seconds:.6f}']
        arguments += ['-protocol_whitelist', 'file', '-f', input_format, '-i', str(self.source)]
        if not precise:
            arguments += ['-ss', f'{trim_seconds:.6f}', '-t', f'{duration:.6f}']
        arguments += ['-map', f'0:{video["index"]}']

        # 現行のメタデータでデュアルモノと判定できる場合は、左右を独立した音声として保存する
        audio_track_count = len(audio)
        if ('デュアルモノ' in self.program.primary_audio_type and len(audio) == 1
                and audio[0].get('channels') == 2):
            audio_track_count = 2
            audio_index = audio[0]['index']
            arguments += ['-filter_complex', f'[0:{audio_index}]asplit=2[l][r];'
                          '[l]pan=mono|c0=c0[main];[r]pan=mono|c0=c1[sub]',
                          '-map', '[main]', '-map', '[sub]']
        else:
            for stream in audio:
                arguments += ['-map', f'0:{stream["index"]}']

        if precise:
            arguments += ['-af', f'atrim=start={absolute_start:.9f}:end={absolute_end:.9f},asetpts=PTS-{absolute_start:.12f}/TB']
        # 同じ MP4 mux と音声経路で QSV を試し、利用できない場合だけソフトウェアに切り替える
        if Config().general.encoder == 'QSVEncC':
            try:
                await self.encode(arguments, duration, audio_track_count, video_filters, hardware=True)
            except VideoClipEncodingError as error:
                if str(error) != 'EncodeFailed':
                    raise
                logging.warning(f'[VideoClipEncodingTask] QSV encoding failed. Falling back. [clip_id: {self.clip.id}]')
                await anyio.Path(self.output).unlink(missing_ok=True)
            else:
                return

        await self.encode(arguments, duration, audio_track_count, video_filters, hardware=False)

    async def encode(
        self, input_arguments: list[str], duration: float, audio_track_count: int, video_filters: list[str], *, hardware: bool,
    ) -> None:
        """
        Args:
            input_arguments: 入力の時刻とストリームを確定した FFmpeg 引数。
            duration: 出力予定時間 (秒)。
            audio_track_count: 保存する音声トラックの数。
            video_filters: デインターレースと先頭補完を行うフィルター。
            hardware: QSV で H.264 をエンコードするか。
        Returns:
            None
        """

        self.clip.encoder = 'QSV' if hardware else 'FFmpeg'
        self.clip.processed_ms = 0
        quality = {'High': 18, 'Standard': 22, 'Low': 28}[self.clip.quality]
        filters = video_filters.copy()
        device: list[str] = []
        if hardware:
            filters.append('format=nv12')
            if os.name != 'nt':
                # VAAPI から QSV デバイスを作成する Linux の経路は、開発機のレンダーノードで検証する
                device = ['-init_hw_device', 'vaapi=va:/dev/dri/renderD128',
                          '-init_hw_device', 'qsv=clip@va', '-filter_hw_device', 'clip']
                filters.append('hwupload=extra_hw_frames=16')
            encoder = ['-c:v', 'h264_qsv', '-global_quality', str(quality)]
        else:
            encoder = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(quality), '-pix_fmt', 'yuv420p']

        def UpdateProgress(line: bytes) -> None:
            if line.startswith(b'out_time_us='):
                value = line.partition(b'=')[2].strip()
                if value.lstrip(b'-').isdigit():
                    milliseconds = max(0, min(round(duration * 1000) - 1, int(value) // 1000))
                    self.clip.processed_ms = max(self.clip.processed_ms, milliseconds)

        # FFmpeg の -maxrate に加え、実際の出力サイズとディスク空き容量も監視する
        try:
            async with asyncio.TaskGroup() as task_group:
                process_task = task_group.create_task(self.runProcess(
                    LIBRARY_PATH['FFmpeg'],
                    ['-nostdin', '-hide_banner', '-loglevel', 'warning', '-progress', 'pipe:1', '-nostats',
                     '-filter_threads', '1', '-filter_complex_threads', '1', *device, *input_arguments,
                     '-vf', ','.join(filters), *encoder, '-threads', '2', '-fps_mode', 'passthrough',
                     '-maxrate', str(VIDEO_MAX_RATE), '-bufsize', str(VIDEO_MAX_RATE * 2),
                     '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart',
                     '-f', 'mp4', '-n', str(self.output)],
                    UpdateProgress, clip_id=self.clip.id,
                ))
                task_group.create_task(self.monitorDisk(process_task, duration))
        except* VideoClipEncodingError as errors:
            raise errors.exceptions[0] from None
        self.clip.state = 'Finalizing'
        result = await self.probe(self.output, 'mov')
        streams = result.get('streams', [])
        try:
            actual_duration = float(result['format']['duration'])
        except (KeyError, ValueError, TypeError) as error:
            raise VideoClipEncodingError('OutputInvalid') from error
        # 切断点を復元できない破損入力や、区間途中で映像が終わるケースを成功扱いにしない
        tolerance = max(0.15, min(0.5, duration / 5))
        video = next((stream for stream in streams if stream['codec_type'] == 'video'), None)
        if video is None or video.get('codec_name') != 'h264' or video.get('pix_fmt') != 'yuv420p':
            raise VideoClipEncodingError('OutputInvalid')
        audio = [stream for stream in streams if stream['codec_type'] == 'audio']
        if len(audio) != audio_track_count or abs(actual_duration - duration) > tolerance:
            raise VideoClipEncodingError('OutputInvalid')
        if any(stream.get('codec_name') != 'aac' for stream in audio):
            raise VideoClipEncodingError('OutputInvalid')
        for stream in (video, *audio):
            try:
                start = float(stream.get('start_time', '0'))
                end = start + float(stream.get('duration', 'nan'))
            except (KeyError, ValueError) as error:
                raise VideoClipEncodingError('OutputInvalid') from error
            if not (0 <= start <= tolerance and abs(end - duration) <= tolerance):
                raise VideoClipEncodingError('OutputInvalid')
        self.clip.duration_ms = round(actual_duration * 1000)

    async def monitorDisk(self, process_task: asyncio.Task[bytes], duration: float) -> None:
        """
        Args:
            process_task: 現在の変換プロセスを回収するタスク。
            duration: 出力予定時間 (秒)。
        Returns:
            None
        """

        maximum_bytes = self.estimateBytes(duration)
        output = anyio.Path(self.output)
        while not process_task.done():
            done, _ = await asyncio.wait({process_task}, timeout=1)
            if done:
                return
            usage = await asyncio.to_thread(shutil.disk_usage, self.output.parent)
            try:
                size = (await output.stat()).st_size
            except FileNotFoundError:
                size = 0
            if usage.free < DISK_RESERVE_BYTES or size > maximum_bytes:
                raise VideoClipEncodingError('InsufficientStorage')

    @staticmethod
    def estimateBytes(duration: float) -> int:
        """
        Args:
            duration: 変換区間の長さ (秒)。
        Returns:
            int: ビットレート上限と mux の余裕を含めた見積もり。
        """

        return int(duration * (VIDEO_MAX_RATE + 4_000_000) / 8) + 32 * 1024**2

    @staticmethod
    async def probe(path: Path, file_format: str) -> ClipMediaInfo:
        """
        Args:
            path: 調査対象の録画または変換結果。
            file_format: 信頼済みメタデータから決めた入力形式。
        Returns:
            ClipMediaInfo: ffprobe のストリームおよびコンテナ情報。
        """

        async with asyncio.timeout(30):
            data = await VideoClipEncodingTask.runProcess(LIBRARY_PATH['FFprobe'], [
                '-v', 'error', '-protocol_whitelist', 'file', '-f', file_format, '-show_programs', '-show_streams', '-show_format', '-of', 'json', str(path),
            ])
        return cast(ClipMediaInfo, json.loads(data))

    async def probeFrames(self, streams: str, interval: str) -> list[ClipMediaFrame]:
        """ MPEG-TS の限られた区間から、実際にデコードできるフレームを調べる。 """

        async with asyncio.timeout(15):
            data = await self.runProcess(LIBRARY_PATH['FFprobe'], [
                '-v', 'error', '-protocol_whitelist', 'file', '-f', 'mpegts', '-threads', '2', '-select_streams', streams,
                '-read_intervals', interval, '-show_frames',
                '-show_entries', 'frame=stream_index,best_effort_timestamp_time,channels',
                '-of', 'json', str(self.source),
            ])
        return cast(list[ClipMediaFrame], json.loads(data).get('frames', []))

    @staticmethod
    async def runProcess(
        executable: str,
        arguments: list[str],
        on_progress: Callable[[bytes], None] | None = None,
        *,
        on_diagnostic: Callable[[bytes], None] | None = None,
        binary_output: bool = False,
        clip_id: str | None = None,
    ) -> bytes:
        """
        Args:
            executable: KonomiTV 同梱の実行ファイル。
            arguments: シェルを介さずに渡す引数。
            on_progress: エンコード進捗の標準出力を受け取る処理。
            on_diagnostic: フレームのタイムスタンプなどを標準エラーから受け取る処理。
            binary_output: 縮小画像をバイト列として取得する場合に指定する。
            clip_id: 変換ジョブのログに紐づける ID。
        Returns:
            bytes: プローブの標準出力。進捗の出力は保存しない。
        """

        # 起動中のキャンセルでも生成されたプロセスを参照できるようにする
        spawn: asyncio.Task[asyncio.subprocess.Process] = asyncio.create_task(asyncio.create_subprocess_exec(
            executable, *arguments,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        ))
        process: asyncio.subprocess.Process | None = None
        try:
            running_process = await asyncio.shield(spawn)
            process = running_process
            assert running_process.stdout is not None
            assert running_process.stderr is not None

            async def ReadOutput(reader: asyncio.StreamReader, limit: int, progress: bool = False) -> bytes:
                data = bytearray()
                async for line in reader:
                    if not progress and on_diagnostic is not None:
                        on_diagnostic(line)
                    if progress and on_progress is not None:
                        on_progress(line)
                    else:
                        data.extend(line)
                        if len(data) > limit:
                            del data[:-limit]
                return bytes(data)

            async def ReadBinary(reader: asyncio.StreamReader) -> bytes:
                data = bytearray()
                while chunk := await reader.read(65536):
                    data.extend(chunk)
                    if len(data) > 2 * 1024**2:
                        raise VideoClipEncodingError('FrameOutputTooLarge')
                return bytes(data)

            async with asyncio.TaskGroup() as task_group:
                stdout = task_group.create_task(ReadBinary(running_process.stdout) if binary_output else ReadOutput(running_process.stdout, 2 * 1024**2, True))
                stderr = task_group.create_task(ReadOutput(running_process.stderr, 16 * 1024))
            if await running_process.wait() != 0:
                error_log = stderr.result().decode('utf-8', errors='replace')
                logging.warning(f'[VideoClipEncodingTask] Encoder error. [clip_id: {clip_id}]\n{error_log}')
                raise VideoClipEncodingError('EncodeFailed' if on_progress is not None else 'ProbeFailed')
            return stdout.result()
        finally:
            if not spawn.done():
                process = await spawn
            elif process is None and not spawn.cancelled() and spawn.exception() is None:
                process = spawn.result()
            if process is not None and process.returncode is None:
                # パイプを排出しながら子プロセスを回収する
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.communicate()
