<template>
    <v-dialog v-model="isShown" max-width="720" scrollable>
        <v-card @keydown.space.stop>
            <v-card-title class="d-flex justify-center pt-6 font-weight-bold">
                録画を切り抜く
            </v-card-title>
            <v-card-text class="pt-2 pb-0">
                <div class="text-body-2 text-text-darken-1 mb-4"
                    v-html="ProgramUtils.decorateProgramInfo(program, 'title')"></div>
                <div class="clip-editor mb-2">
                    <div class="clip-preview">
                        <canvas ref="previewCanvas" class="clip-preview__canvas" width="640" height="360"
                            aria-label="切り抜きプレビュー" role="img"></canvas>
                        <span v-if="!hasPreviewFrame" class="clip-preview__placeholder text-caption text-text-darken-1">映像を読み込んでいます…</span>
                    </div>
                    <div class="clip-editor__controls">
                        <VideoClipTimeline ref="timeline" v-model:selection="timelineRange" v-model:playhead="playheadMs"
                            :duration-ms="durationMs" :sprite-url="spriteUrl" :tile="program.recorded_video.thumbnail_info?.tile ?? null"
                            :format-position="formatPosition" @update:selection="setTimelineRange"
                            @interact="emit('pausePreview')" @seek="seekPosition" />
                        <div class="d-flex flex-wrap ga-2 text-caption clip-editor__times" aria-label="切り抜き範囲の時刻">
                            <span>開始 {{formatPosition(timelineRange[0])}}</span>
                            <span>終了 {{formatPosition(timelineRange[1])}}</span>
                            <span v-if="range !== null">長さ {{formatPosition(range[1] - range[0])}}</span>
                        </div>
                        <div class="d-flex flex-wrap align-center mb-2">
                            <span class="text-body-2 mr-auto">再生位置 {{formatPosition(playheadMs)}}</span>
                            <v-btn size="small" variant="text" color="text" :disabled="range === null && !previewPlaying"
                                @click="preview">
                                <Icon :icon="previewPlaying ? 'fluent:pause-16-regular' : 'fluent:play-16-regular'" width="16px" />
                                <span class="ml-1">{{previewPlaying ? '一時停止' : '範囲を再生'}}</span>
                            </v-btn>
                        </div>
                    </div>
                </div>
                <v-row dense>
                    <v-col v-for="boundary in boundaries" :key="boundary.label" cols="12" sm="6">
                        <v-text-field v-model="boundary.text.value" :label="boundary.label"
                            variant="outlined" density="comfortable" color="primary" hide-details />
                        <div class="d-flex flex-wrap mt-1">
                            <v-btn size="small" variant="text" color="text" @click="setCurrentPosition(boundary.text)">
                                <Icon icon="fluent:clock-16-regular" width="16px" />
                                <span class="ml-1">現在位置を使う</span>
                            </v-btn>
                            <v-btn size="small" variant="text" color="text"
                                :disabled="parsePosition(boundary.text.value) === null" @click="seek(boundary.text.value)">
                                <Icon icon="fluent:arrow-enter-16-regular" width="16px" />
                                <span class="ml-1">この位置へ移動</span>
                            </v-btn>
                        </div>
                    </v-col>
                </v-row>
                <div class="d-flex flex-wrap align-center mt-1">
                    <span v-if="range === null" class="text-body-2 text-error">開始位置と終了位置を録画の範囲内で指定してください。</span>
                    <v-spacer />
                    <v-btn size="small" variant="text" color="text" @click="resetRange">
                        <Icon icon="fluent:arrow-reset-20-filled" width="16px" />
                        <span class="ml-1">リセット</span>
                    </v-btn>
                </div>
                <v-row class="mt-2" dense>
                    <v-col cols="12" sm="4">
                        <v-select v-model="quality" :items="qualityItems" label="保存画質"
                            variant="outlined" density="comfortable" color="primary" hide-details />
                    </v-col>
                    <v-col cols="12" sm="8">
                        <v-text-field v-model="filename" label="保存ファイル名" :placeholder="defaultFilename" persistent-placeholder
                            maxlength="240" variant="outlined" density="comfortable" color="primary" hide-details />
                    </v-col>
                </v-row>
                <v-alert v-if="loadError" variant="tonal" color="error" class="mt-4">
                    {{loadError}}
                    <v-btn variant="text" size="small" color="text" @click="refreshKey++">
                        <Icon icon="fluent:arrow-clockwise-16-regular" width="16px" />
                        <span class="ml-1">再読み込み</span>
                    </v-btn>
                </v-alert>
                <v-list v-if="clips.length > 0" class="mt-3" bg-color="transparent" density="compact">
                    <v-list-item v-for="clip in clips" :key="clip.id" class="px-0">
                        <div class="d-flex flex-wrap align-center ga-2 py-2">
                            <div class="clip-job-details flex-grow-1">
                                <div class="text-body-2">{{clip.filename}}</div>
                                <div class="text-caption text-text-darken-1" aria-live="polite">
                                    {{jobStatus(clip)}}
                                </div>
                                <v-progress-linear v-if="VideoClips.isProcessing(clip)" class="mt-1"
                                    color="secondary" rounded :model-value="progress(clip)"
                                    :indeterminate="clip.state === 'Finalizing' || clip.state === 'Cancelling'"
                                    :aria-label="`MP4 変換の進捗 ${Math.floor(progress(clip))}%`" />
                            </div>
                            <v-btn v-if="clip.state === 'Completed'" size="small" variant="text" color="secondary"
                                :loading="pendingClipId === clip.id" :disabled="pendingClipId !== null"
                                @click="downloadClip(clip)">
                                <Icon icon="fluent:arrow-download-16-filled" width="16px" />
                                <span class="ml-1">ダウンロード</span>
                            </v-btn>
                            <v-btn v-else-if="clip.state === 'Running' || clip.state === 'Finalizing'"
                                size="small" variant="text" color="text" :loading="pendingClipId === clip.id"
                                :disabled="pendingClipId !== null" @click="cancelClip(clip)">
                                <Icon icon="fluent:dismiss-16-filled" width="16px" />
                                <span class="ml-1">変換をキャンセル</span>
                            </v-btn>
                        </div>
                    </v-list-item>
                </v-list>
            </v-card-text>
            <v-card-actions class="pt-4 px-6 pb-6">
                <v-spacer />
                <v-btn color="text" variant="text" @click="isShown = false">
                    <Icon icon="fluent:dismiss-16-filled" width="18px" height="18px" />
                    <span class="ml-1">閉じる</span>
                </v-btn>
                <v-btn class="px-3" height="40" color="secondary" variant="flat" :loading="isStarting"
                    :disabled="isLoading || loadError !== null || range === null || hasActiveClip" @click="startClip">
                    <Icon icon="fluent:cut-24-regular" width="18px" height="18px" />
                    <span class="ml-1">MP4 に変換</span>
                </v-btn>
            </v-card-actions>
        </v-card>
    </v-dialog>
</template>
<script setup lang="ts">

import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue';

import VideoClipTimeline from '@/components/Videos/Dialogs/VideoClipTimeline.vue';
import Message from '@/message';
import VideoClips, { type IVideoClip, type VideoClipQuality } from '@/services/VideoClips';
import Videos, { type IRecordedProgram } from '@/services/Videos';
import useUserStore from '@/stores/UserStore';
import Utils from '@/utils';
import { ProgramUtils } from '@/utils/ProgramUtils';

const props = defineProps<{
    program: IRecordedProgram;
    getPlaybackPosition: () => number | null;
    getPreviewVideo: () => HTMLVideoElement | null;
    previewPlaying: boolean;
}>();
const emit = defineEmits<{
    seek: [seconds: number];
    preview: [startSeconds: number, endSeconds: number];
    pausePreview: [];
}>();
const isShown = defineModel<boolean>({required: true});
const userStore = useUserStore();

const timeline = ref<InstanceType<typeof VideoClipTimeline> | null>(null);
const previewCanvas = ref<HTMLCanvasElement | null>(null);
const hasPreviewFrame = ref(false);
const playheadMs = ref(0);
const timelineRange = ref<[number, number]>([0, 0]);
const spriteUrl = computed(() => Videos.getThumbnailTileURL(props.program.id));
const startText = ref('');
const endText = ref('');
const boundaries = [{label: '開始位置', text: startText}, {label: '終了位置', text: endText}];
const quality = ref<VideoClipQuality>('Standard');
const qualityItems: {title: string; value: VideoClipQuality}[] = [
    {title: '高画質', value: 'High'},
    {title: '標準画質', value: 'Standard'},
    {title: '低画質', value: 'Low'},
];
const filename = ref('');
const clips = ref<IVideoClip[]>([]);
const isLoading = ref(true);
const isStarting = ref(false);
const pendingClipId = ref<string | null>(null);
const loadError = ref<string | null>(null);
const refreshKey = ref(0);
let isMounted = true;
let clipsRevision = 0;

const durationMs = computed(() => Math.round(props.program.recorded_video.duration * 1000));
const range = computed<[number, number] | null>(() => {
    const start = parsePosition(startText.value);
    const end = parsePosition(endText.value);
    return start !== null && end !== null && start < end ? [start, end] : null;
});
watch(range, (value) => {
    if (value !== null) timelineRange.value = value;
});
const hasActiveClip = computed(() => clips.value.some(VideoClips.isProcessing));
const defaultFilename = computed(() => {
    const selection = range.value;
    if (selection === null) return '';
    return `${props.program.title}_${formatPosition(selection[0]).replaceAll(':', '-')}`
        + `-${formatPosition(selection[1]).replaceAll(':', '-')}.mp4`;
});

function formatPosition(ms: number): string {
    const hours = Math.floor(ms / 3600000);
    const minutes = Math.floor(ms / 60000) % 60;
    const seconds = Math.floor(ms / 1000) % 60;
    const decimal = ms % 1000;
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}.${String(decimal).padStart(3, '0')}`;
}

function parsePosition(text: string): number | null {
    const normalized = text.trim();
    const clock = /^(\d+):([0-5]\d):([0-5]\d(?:\.\d{1,3})?)$/.exec(normalized);
    let seconds: number;
    if (clock !== null) {
        seconds = Number(clock[1]) * 3600 + Number(clock[2]) * 60 + Number(clock[3]);
    } else if (/^\d+(?:\.\d{1,3})?$/.test(normalized)) {
        seconds = Number(normalized);
    } else {
        return null;
    }
    const ms = Math.round(seconds * 1000);
    return Number.isSafeInteger(ms) && ms >= 0 && ms <= durationMs.value ? ms : null;
}

function setTimelineRange([start, end]: [number, number]) {
    startText.value = formatPosition(start);
    endText.value = formatPosition(end);
}

function resetRange() {
    const current = Math.round((props.getPlaybackPosition() ?? 0) * 1000);
    const start = Math.max(0, Math.min(current, durationMs.value - 30000));
    setTimelineRange([start, Math.min(start + 30000, durationMs.value)]);
    timeline.value?.center(start);
}

function setCurrentPosition(target: Ref<string>) {
    const position = props.getPlaybackPosition();
    if (position === null) {
        Message.warning('映像の読み込み後に現在位置を指定してください。');
        return;
    }
    target.value = formatPosition(Math.max(0, Math.min(durationMs.value, Math.round(position * 1000))));
}

function seek(text: string) {
    const position = parsePosition(text);
    if (position !== null) seekPosition(position);
}

function seekPosition(ms: number) {
    playheadMs.value = ms;
    timeline.value?.center(ms);
    emit('seek', ms / 1000);
}

function preview() {
    if (props.previewPlaying) {
        emit('pausePreview');
        return;
    }
    if (range.value === null) return;
    playheadMs.value = range.value[0];
    timeline.value?.center(playheadMs.value);
    emit('preview', range.value[0] / 1000, range.value[1] / 1000);
}

// プレイヤーがすでにデコードしたフレームを表示し、編集用の別ストリームは開始しない
watch(isShown, (shown, _, onCleanup) => {
    if (!shown) return;
    hasPreviewFrame.value = false;
    playheadMs.value = Math.max(0, Math.min(durationMs.value, Math.round((props.getPlaybackPosition() ?? 0) * 1000)));
    let frame: number;
    let lastVideo: HTMLVideoElement | null = null;
    let lastTime = -1;
    const draw = () => {
        const video = props.getPreviewVideo();
        const canvas = previewCanvas.value;
        if (video !== null && canvas !== null && video.readyState >= 2 && !video.seeking) {
            if (video !== lastVideo || video.currentTime !== lastTime) {
                const context = canvas.getContext('2d');
                const scale = Math.min(canvas.width / video.videoWidth, canvas.height / video.videoHeight);
                if (context !== null && Number.isFinite(scale)) {
                    const width = scale * video.videoWidth;
                    const height = scale * video.videoHeight;
                    context.clearRect(0, 0, canvas.width, canvas.height);
                    context.drawImage(video, (canvas.width - width) / 2, (canvas.height - height) / 2, width, height);
                    hasPreviewFrame.value = true;
                }
                lastVideo = video;
                lastTime = video.currentTime;
            }
            if (props.previewPlaying) {
                playheadMs.value = Math.min(durationMs.value, Math.max(0, Math.round(video.currentTime * 1000)));
                timeline.value?.center(playheadMs.value);
            }
        }
        frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    onCleanup(() => cancelAnimationFrame(frame));
});

function progress(clip: IVideoClip): number {
    const duration = clip.end_position_ms - clip.start_position_ms;
    return Math.max(0, Math.min(100, clip.processed_ms / duration * 100));
}

function jobStatus(clip: IVideoClip): string {
    switch (clip.state) {
        case 'Running': return `MP4 に変換しています... ${Math.floor(progress(clip))}%`;
        case 'Finalizing': return 'MP4 を確認しています...';
        case 'Cancelling': return '変換をキャンセルしています...';
        case 'Cancelled': return '変換をキャンセルしました。';
        case 'Completed': return 'ダウンロードできます。';
        case 'Failed': return VideoClips.getFailureMessage(clip);
    }
}

function isCurrentAccount(token: string | null): boolean {
    return isMounted && token !== null && Utils.getAccessToken() === token;
}

function showError(error: unknown, fallback: string) {
    Message.error(error instanceof Error ? error.message : fallback);
}

// 一覧は表示中だけ取得し、切り替え前のリクエストから状態を反映させない
watch([isShown, refreshKey], ([shown], _, onCleanup) => {
    if (!shown) return;
    if (startText.value === '') resetRange();
    const token = Utils.getAccessToken();
    const request = new AbortController();
    let timer: number | undefined;
    onCleanup(() => {
        request.abort();
        window.clearTimeout(timer);
    });

    const refresh = async () => {
        const revision = clipsRevision;
        try {
            const updated = await VideoClips.list(props.program.id, request.signal);
            if (request.signal.aborted || !isCurrentAccount(token)) return;
            if (revision === clipsRevision) {
                for (const clip of updated) {
                    const old = clips.value.find((item) => item.id === clip.id);
                    if (old === undefined || !VideoClips.isProcessing(old)) continue;
                    if (clip.state === 'Completed') Message.success('MP4 の変換が完了しました。');
                    if (clip.state === 'Failed') Message.error(VideoClips.getFailureMessage(clip));
                    if (clip.state === 'Cancelled') Message.info('変換をキャンセルしました。');
                }
                clips.value = updated;
                loadError.value = null;
            }
        } catch (error) {
            if (request.signal.aborted || !isCurrentAccount(token)) return;
            loadError.value = error instanceof Error ? error.message : '切り抜きの状態を取得できませんでした。';
        } finally {
            if (!request.signal.aborted && isCurrentAccount(token)) {
                isLoading.value = false;
                if (hasActiveClip.value || isStarting.value || pendingClipId.value !== null) {
                    timer = window.setTimeout(refresh, 1000);
                }
            }
        }
    };

    isLoading.value = true;
    void refresh();
});

watch(() => userStore.is_logged_in, (loggedIn) => {
    if (loggedIn) return;
    isShown.value = false;
    clips.value = [];
});
onBeforeUnmount(() => { isMounted = false; });

async function startClip() {
    if (range.value === null || isStarting.value || hasActiveClip.value) return;
    const token = Utils.getAccessToken();
    const [start, end] = range.value;
    isStarting.value = true;
    try {
        const clip = await VideoClips.create(props.program.id, {
            start_position_ms: start,
            end_position_ms: end,
            quality: quality.value,
            filename: filename.value.trim() || undefined,
        });
        if (!isCurrentAccount(token)) return;
        clipsRevision++;
        clips.value = [clip, ...clips.value.filter((item) => item.id !== clip.id)];
        Message.info('MP4 の変換を開始しました。');
        refreshKey.value++;
    } catch (error) {
        if (isCurrentAccount(token)) showError(error, 'MP4 変換を開始できませんでした。');
    } finally {
        isStarting.value = false;
    }
}

async function cancelClip(clip: IVideoClip) {
    if (pendingClipId.value !== null) return;
    const token = Utils.getAccessToken();
    pendingClipId.value = clip.id;
    try {
        const updated = await VideoClips.cancel(clip);
        if (!isCurrentAccount(token)) return;
        clipsRevision++;
        // キャンセルの到着前にジョブが終了した場合、DELETE は成果物を削除する
        if (VideoClips.isProcessing(updated)) {
            clips.value = clips.value.map((item) => item.id === clip.id ? updated : item);
        } else {
            clips.value = clips.value.filter((item) => item.id !== clip.id);
            Message.info('切り抜きを取り消しました。');
        }
        refreshKey.value++;
    } catch (error) {
        if (isCurrentAccount(token)) showError(error, 'MP4 変換をキャンセルできませんでした。');
    } finally {
        pendingClipId.value = null;
    }
}

async function downloadClip(clip: IVideoClip) {
    if (pendingClipId.value !== null) return;
    const token = Utils.getAccessToken();
    pendingClipId.value = clip.id;
    try {
        const url = await VideoClips.authorizeDownload(clip);
        if (!isCurrentAccount(token)) return;
        const link = document.createElement('a');
        link.href = url;
        link.download = clip.filename;
        link.click();
    } catch (error) {
        if (isCurrentAccount(token)) showError(error, 'MP4 をダウンロードできませんでした。');
    } finally {
        pendingClipId.value = null;
    }
}

</script>
<style lang="scss" scoped>

.clip-editor {
    @include smartphone-horizontal {
        display: grid;
        grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
        align-items: start;
        gap: 12px;
    }

    &__controls {
        min-width: 0;
    }

    &__times {
        font-variant-numeric: tabular-nums;
    }
}

.clip-preview {
    position: relative;
    margin-inline: auto;
    width: min(100%, 400px);
    background: #000;
    border-radius: 5px;
    overflow: hidden;

    @include smartphone-horizontal {
        width: min(100%, 245px);
    }

    @include smartphone-horizontal-short {
        width: min(100%, 200px);
    }

    &__canvas {
        display: block;
        width: 100%;
        aspect-ratio: 16 / 9;
    }

    &__placeholder {
        position: absolute;
        inset: 0;
        display: grid;
        place-items: center;
    }
}

.clip-job-details {
    min-width: 0;
    overflow-wrap: anywhere;
}

</style>
