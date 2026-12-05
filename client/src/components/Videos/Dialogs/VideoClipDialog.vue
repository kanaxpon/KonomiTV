<template>
    <v-dialog v-model="isShown" max-width="720" content-class="clip-dialog" scrollable>
        <v-card class="clip-dialog__card" :style="viewportStyle" @keydown="stopPlayerShortcut">
            <v-card-title class="d-flex justify-center pt-6 font-weight-bold clip-dialog__title">
                録画を切り抜く
            </v-card-title>
            <v-card-text class="pt-2 pb-0 clip-dialog__body">
                <div class="text-body-2 text-text-darken-1 clip-dialog__program mb-4"
                    v-html="ProgramUtils.decorateProgramInfo(program, 'title')"></div>
                <v-sheet class="clip-editor mb-4 pa-3" color="background-lighten-1" rounded="lg">
                    <div class="clip-preview overflow-hidden rounded">
                        <canvas ref="previewCanvas" class="clip-preview__canvas" width="640" height="360"
                            aria-label="切り抜きプレビュー" role="img"></canvas>
                        <video v-show="isPreviewVisible" ref="rangeVideo" class="clip-preview__frame" playsinline
                            disableremoteplayback preload="none" aria-label="範囲プレビュー"
                            @playing="onPreviewPlaying" @waiting="onPreviewWaiting" @pause="onPreviewPause"
                            @timeupdate="updateRangePosition" @ended="pauseRangePreview" @error="onPreviewError"></video>
                        <img v-if="displayedFrame !== null && !isPreviewVisible" class="clip-preview__frame"
                            :src="`data:image/jpeg;base64,${displayedFrame.image}`" alt="現在の切り抜きフレーム">
                        <div v-if="showPreviewLoading || previewError" class="clip-preview__overlay" role="status">
                            <v-progress-circular v-if="showPreviewLoading" indeterminate color="white" size="24" width="2" />
                            <span class="text-caption text-white">
                                {{showPreviewLoading ? '映像を取得中…' : '映像を取得できませんでした。'}}
                            </span>
                        </div>
                    </div>
                    <div class="clip-editor__controls">
                        <div class="text-center text-body-2 mt-2 clip-editor__times">
                            再生位置 {{VideoClips.formatPosition(playheadMs)}}
                        </div>
                        <div class="d-flex justify-center align-center mx-auto mb-2 clip-editor__playback" role="group" aria-label="プレビュー操作"
                            @keydown="onFrameKeydown">
                            <v-btn variant="text" color="text" height="44" class="px-2" aria-label="前のフレーム"
                                :disabled="currentFrame?.first === true"
                                @click="stepFrame(-1)">
                                <Icon icon="fluent:chevron-left-16-regular" width="18px" />
                                <span class="ml-1">−1コマ</span>
                            </v-btn>
                            <v-btn variant="text" color="text" height="44" class="px-2" :disabled="range === null && !previewPlaying"
                                @click="preview">
                                <Icon :icon="previewPlaying ? 'fluent:pause-16-regular' : 'fluent:play-16-regular'" width="18px" />
                                <span class="ml-1">{{previewPlaying ? '一時停止' : '範囲を再生'}}</span>
                            </v-btn>
                            <v-btn variant="text" color="text" height="44" class="px-2" aria-label="次のフレーム"
                                :disabled="currentFrame?.last === true"
                                @click="stepFrame(1)">
                                <Icon icon="fluent:chevron-right-16-regular" width="18px" />
                                <span class="ml-1">＋1コマ</span>
                            </v-btn>
                        </div>
                        <VideoClipTimeline ref="timeline" v-model:selection="timelineRange" v-model:playhead="playheadMs"
                            :duration-ms="durationMs" :sprite-url="spriteUrl" :tile="program.recorded_video.thumbnail_info?.tile ?? null"
                            :format-position="VideoClips.formatPosition" @update:selection="setTimelineRange"
                            @interact="pauseRangePreview()" @seek="seekPosition" />
                        <div class="d-flex justify-center align-baseline ga-2 mt-1">
                            <span class="text-caption text-text-darken-1">切り抜き時間</span>
                            <output class="text-body-1 font-weight-bold text-secondary clip-editor__times" aria-live="off">
                                {{range === null ? '—' : VideoClips.formatPosition(range[1] - range[0])}}
                            </output>
                        </div>
                    </div>
                </v-sheet>
                <div class="clip-boundaries">
                    <div v-for="boundary in boundaries" :key="boundary.label" class="clip-boundaries__field">
                        <v-text-field v-model="boundary.text.value" :label="boundary.label"
                            @update:model-value="clearBoundaryFrame(boundary.end)"
                            variant="outlined" density="compact" color="primary" hide-details />
                        <div class="d-flex flex-wrap clip-boundaries__actions">
                            <v-btn size="small" class="clip-setting-button" variant="text" color="text" @click="setCurrentPosition(boundary.end)">
                                <Icon icon="fluent:clock-16-regular" width="16px" />
                                <span class="ml-1">{{currentFrame !== null && (!boundary.end || currentFrame.end_ms !== null)
                                    ? (boundary.end ? '終了点に設定' : '開始点に設定') : '現在位置を使う'}}</span>
                            </v-btn>
                            <v-btn size="small" class="clip-setting-button" variant="text" color="text" aria-label="この位置を確認"
                                v-ftooltip.bottom="'この位置を確認'" :disabled="parsePosition(boundary.text.value) === null"
                                @click="seek(boundary.text.value)">
                                <Icon icon="fluent:arrow-enter-16-regular" width="16px" />
                                <span class="ml-1 clip-boundaries__seek-label">この位置を確認</span>
                            </v-btn>
                        </div>
                    </div>
                </div>
                <div class="d-flex flex-wrap align-center">
                    <span v-if="range === null" class="text-body-2 text-error">開始位置と終了位置を録画の範囲内で指定してください。</span>
                    <v-spacer />
                    <v-btn size="small" class="clip-setting-button" variant="text" color="text" @click="resetRange">
                        <Icon icon="fluent:arrow-reset-20-filled" width="16px" />
                        <span class="ml-1">リセット</span>
                    </v-btn>
                </div>
                <div class="clip-save-settings">
                    <v-select v-model="quality" :items="qualityItems" label="保存画質"
                        variant="outlined" density="compact" color="primary" hide-details />
                    <v-text-field v-model="filename" label="保存ファイル名" :placeholder="defaultFilename" persistent-placeholder
                        maxlength="240" variant="outlined" density="compact" color="primary" hide-details />
                </div>
                <v-alert v-if="loadError" variant="tonal" color="error" class="mt-4">
                    {{loadError}}
                    <v-btn variant="text" size="small" color="text" @click="refreshKey++">
                        <Icon icon="fluent:arrow-clockwise-16-regular" width="16px" />
                        <span class="ml-1">再読み込み</span>
                    </v-btn>
                </v-alert>
                <v-btn v-if="completedClipCount > 0" block variant="text" color="text" class="mt-3 justify-start"
                    :aria-expanded="showCompletedClips" @click="showCompletedClips = !showCompletedClips">
                    <Icon :icon="showCompletedClips ? 'fluent:chevron-up-16-regular' : 'fluent:chevron-down-16-regular'" width="16px" />
                    <span class="ml-1">書き出し済み動画 ({{completedClipCount}})</span>
                </v-btn>
                <v-list v-if="visibleClips.length > 0" class="mt-3 rounded-lg clip-export-list" bg-color="background-lighten-1" density="compact">
                    <v-list-item v-for="clip in visibleClips" :key="clip.id" class="px-3">
                        <div class="d-flex flex-wrap align-center ga-2 py-2">
                            <div class="clip-job-details flex-grow-1">
                                <div class="text-body-2">{{clip.filename}}</div>
                                <div class="text-caption text-text-darken-1" aria-live="polite">
                                    {{VideoClips.formatStatus(clip)}}
                                </div>
                                <v-progress-linear v-if="VideoClips.isProcessing(clip)" class="mt-1"
                                    color="secondary" rounded :model-value="VideoClips.progress(clip)"
                                    :indeterminate="clip.state === 'Finalizing' || clip.state === 'Cancelling'"
                                    :aria-label="`書き出しの進捗 ${Math.floor(VideoClips.progress(clip))}%`" />
                            </div>
                            <v-btn v-if="clip.state === 'Completed'" size="small" variant="text" color="secondary"
                                @click="saveClipHeading = '切り抜き動画を保存'; saveClip = clip">
                                <Icon icon="fluent:arrow-download-16-filled" width="16px" />
                                <span class="ml-1">動画を保存</span>
                            </v-btn>
                            <v-btn v-else-if="clip.state === 'Running' || clip.state === 'Finalizing'"
                                size="small" variant="text" color="text" :loading="pendingClipId === clip.id"
                                :disabled="pendingClipId !== null" @click="cancelClip(clip)">
                                <Icon icon="fluent:dismiss-16-filled" width="16px" />
                                <span class="ml-1">書き出しをキャンセル</span>
                            </v-btn>
                        </div>
                    </v-list-item>
                </v-list>
            </v-card-text>
            <v-card-actions class="pt-4 px-6 pb-6 clip-dialog__actions">
                <v-spacer />
                <v-btn color="text" variant="text" height="44" @click="isShown = false">
                    <Icon icon="fluent:dismiss-16-filled" width="18px" height="18px" />
                    <span class="ml-1">閉じる</span>
                </v-btn>
                <v-btn class="px-3" height="44" color="secondary" variant="flat" :loading="isStarting"
                    :disabled="isLoading || loadError !== null || range === null || hasActiveClip" @click="startClip">
                    <Icon icon="fluent:cut-24-regular" width="18px" height="18px" />
                    <span class="ml-1">MP4に書き出す</span>
                </v-btn>
            </v-card-actions>
        </v-card>
    </v-dialog>
    <VideoClipSaveDialog v-model="saveClip" :heading="saveClipHeading" show-library-link />
</template>
<script setup lang="ts">

import Hls from 'hls.js';
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue';

import VideoClipSaveDialog from '@/components/Videos/Dialogs/VideoClipSaveDialog.vue';
import VideoClipTimeline from '@/components/Videos/Dialogs/VideoClipTimeline.vue';
import Message from '@/message';
import APIClient from '@/services/APIClient';
import VideoClips, { type IVideoClip, type IVideoClipFrame, type VideoClipQuality } from '@/services/VideoClips';
import Videos, { type IRecordedProgram } from '@/services/Videos';
import useUserStore from '@/stores/UserStore';
import Utils from '@/utils';
import { ProgramUtils } from '@/utils/ProgramUtils';

const props = defineProps<{
    program: IRecordedProgram;
    getPlaybackPosition: () => number | null;
    getPreviewVideo: () => HTMLVideoElement | null;
}>();
const isShown = defineModel<boolean>({required: true});
const userStore = useUserStore();
const viewportStyle = ref({});
watch(isShown, (shown, _, onCleanup) => {
    const viewport = window.visualViewport;
    if (!shown || viewport === null) return;
    // ソフトウェアキーボードの表示中は実際に見えている領域へダイアログを収める
    const update = () => {
        viewportStyle.value = viewport.scale === 1 && viewport.height < window.innerHeight ? {
            '--clip-viewport-height': `${viewport.height}px`,
            '--clip-viewport-offset': `${viewport.offsetTop + (viewport.height - window.innerHeight) / 2}px`,
        } : {};
    };
    update();
    viewport.addEventListener('resize', update);
    viewport.addEventListener('scroll', update);
    onCleanup(() => {
        viewport.removeEventListener('resize', update);
        viewport.removeEventListener('scroll', update);
        viewportStyle.value = {};
    });
});


const timeline = ref<InstanceType<typeof VideoClipTimeline> | null>(null);
const previewCanvas = ref<HTMLCanvasElement | null>(null);
const rangeVideo = ref<HTMLVideoElement | null>(null);
const isPreviewVisible = ref(false);
const isPreviewLoading = ref(false);
const previewPlaying = ref(false);
let previewHls: Hls | null = null;
let previewKeepAlive: number | undefined;
let previewKeepAliveRequest: AbortController | null = null;
let previewEnd = 0;
let previewAnimation = 0;
let previewRun = 0;
const showPreviewLoading = ref(false);
const previewError = ref(false);
const playheadMs = ref(0);
const timelineRange = ref<[number, number]>([0, 0]);
const spriteUrl = computed(() => Videos.getThumbnailTileURL(props.program.id));
const startText = ref('');
const endText = ref('');
const boundaries = [{label: '開始位置', text: startText, end: false}, {label: '終了位置', text: endText, end: true}];
const currentFrame = shallowRef<IVideoClipFrame | null>(null);
const displayedFrame = shallowRef<IVideoClipFrame | null>(null);
const isFindingFrame = ref(false);
watch(() => isFindingFrame.value || isPreviewLoading.value, (loading, _, onCleanup) => {
    if (!loading) {
        showPreviewLoading.value = false;
        return;
    }
    // キャッシュ済みのコマ送りや短い取得では、表示を点滅させない
    const timer = window.setTimeout(() => { showPreviewLoading.value = true; }, 150);
    onCleanup(() => window.clearTimeout(timer));
});
let frameWindow: IVideoClipFrame[] = [];
let frameRequest: AbortController | null = null;
const queuedSteps: Array<-1 | 1> = [];
const startFrame = ref<string>();
const endFrame = ref<string>();
const quality = ref<VideoClipQuality>('Standard');
const qualityItems: {title: string; value: VideoClipQuality}[] = [
    {title: '高画質', value: 'High'},
    {title: '標準画質', value: 'Standard'},
    {title: '低画質', value: 'Low'},
];
const filename = ref('');
const clips = ref<IVideoClip[]>([]);
const showCompletedClips = ref(false);
const completedClipCount = computed(() => clips.value.filter((clip) => clip.state === 'Completed').length);
const visibleClips = computed(() => clips.value.filter((clip) => showCompletedClips.value || clip.state !== 'Completed'));
const saveClipHeading = ref('切り抜き動画を保存');
const saveClip = ref<IVideoClip | null>(null);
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
    pauseRangePreview();
    if (value !== null) timelineRange.value = value;
});
const hasActiveClip = computed(() => clips.value.some(VideoClips.isProcessing));
const defaultFilename = computed(() => {
    const selection = range.value;
    if (selection === null) return '';
    return `${props.program.title}_${VideoClips.formatPosition(selection[0]).replaceAll(':', '-')}`
        + `-${VideoClips.formatPosition(selection[1]).replaceAll(':', '-')}.mp4`;
});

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
    if (parsePosition(startText.value) !== start) startFrame.value = undefined;
    if (parsePosition(endText.value) !== end) endFrame.value = undefined;
    startText.value = VideoClips.formatPosition(start);
    endText.value = VideoClips.formatPosition(end);
}

function resetRange() {
    pauseRangePreview();
    startFrame.value = undefined;
    endFrame.value = undefined;
    const current = playheadMs.value;
    const start = Math.max(0, Math.min(current, durationMs.value - 30000));
    setTimelineRange([start, Math.min(start + 30000, durationMs.value)]);
    timeline.value?.center(start);
}

function setCurrentPosition(end: boolean) {
    // コマ送りで取得した参照を優先し、表示上のミリ秒への丸めで書き出し位置が変わらないようにする
    if (currentFrame.value !== null && (!end || currentFrame.value.end_ms !== null)) {
        setFrameBoundary(end);
        return;
    }
    const target = end ? endText : startText;
    clearBoundaryFrame(end);
    target.value = VideoClips.formatPosition(playheadMs.value);
}

function seek(text: string) {
    const position = parsePosition(text);
    if (position !== null) seekPosition(position);
}

function seekPosition(ms: number) {
    clearFramePreview();
    playheadMs.value = ms;
    timeline.value?.center(ms);
    void stepFrame(0);
}

function clearBoundaryFrame(end: boolean) {
    if (end) endFrame.value = undefined;
    else startFrame.value = undefined;
}

function clearFramePreview() {
    frameRequest?.abort();
    frameRequest = null;
    frameWindow = [];
    currentFrame.value = null;
    queuedSteps.length = 0;
    isFindingFrame.value = false;
}

function setFrameBoundary(end: boolean) {
    const frame = currentFrame.value;
    if (frame === null) return;
    if (end && frame.end_ms !== null) {
        endText.value = VideoClips.formatPosition(frame.end_ms);
        endFrame.value = frame.reference;
    } else if (!end) {
        startText.value = VideoClips.formatPosition(frame.position_ms);
        startFrame.value = frame.reference;
    }
}

function stopPlayerShortcut(event: KeyboardEvent) {
    // Esc は Vuetify のダイアログ操作に任せ、編集操作は背後のプレイヤーに渡さない
    if (event.key !== 'Escape') event.stopPropagation();
}

function onFrameKeydown(event: KeyboardEvent) {
    if (event.isComposing || event.keyCode === 229 || event.defaultPrevented ||
        event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    event.stopPropagation();
    void stepFrame(event.key === 'ArrowLeft' ? -1 : 1);
}

async function stepFrame(direction: -1 | 0 | 1) {
    pauseRangePreview();
    previewError.value = false;
    if (direction !== 0) queuedSteps.push(direction);
    if (frameRequest !== null) return;
    const controller = new AbortController();
    frameRequest = controller;
    let step: -1 | 0 | 1 | undefined = direction === 0 ? 0 : queuedSteps.shift();
    try {
        while (step !== undefined && !controller.signal.aborted) {
            const current = currentFrame.value;
            if ((step === -1 && current?.first) || (step === 1 && current?.last)) {
                step = queuedSteps.shift();
                continue;
            }
            const index = current === null ? -1 : frameWindow.findIndex((frame) => frame.pts === current.pts);
            let next = index < 0 ? undefined : frameWindow[index + step];
            if (next === undefined) {
                isFindingFrame.value = true;
                const anchor = current?.position_ms ?? playheadMs.value;
                const frames = await VideoClips.getFrames(props.program.id, anchor, step, current?.pts, controller.signal);
                if (controller.signal.aborted) return;
                frameWindow = frames;
                const nearest = current === null
                    ? frames.findLastIndex((frame) => frame.position_ms <= anchor)
                    : frames.findIndex((frame) => frame.pts === current.pts);
                if (nearest === -1 && (current !== null || !frames[0]?.first)) {
                    throw new Error('基準となるフレームを確認できませんでした。');
                }
                const frame = frames[Math.max(0, nearest)];
                next = frames[Math.max(0, nearest) + step];
                // 録画端では最後に取得できたコマを表示し、そこから先の操作だけ無効化する
                if (next === undefined && ((step === -1 && frame?.first) || (step === 1 && frame?.last))) next = frame;
                if (next === undefined) throw new Error('隣接するフレームを取得できませんでした。');
            }
            step = queuedSteps.shift();
            currentFrame.value = next;
            displayedFrame.value = next;
            isPreviewVisible.value = false;
            playheadMs.value = next.position_ms;
            timeline.value?.center(playheadMs.value);
        }
    } catch (error) {
        if (!controller.signal.aborted) {
            previewError.value = true;
            showError(error, 'この位置のフレームを取得できませんでした。');
        }
    } finally {
        if (frameRequest === controller) {
            frameRequest = null;
            queuedSteps.length = 0;
            isFindingFrame.value = false;
        }
    }
}

function pauseRangePreview() {
    if (!previewPlaying.value) return;
    previewPlaying.value = false;
    isPreviewLoading.value = false;
    previewRun++;
    rangeVideo.value?.pause();
    previewHls?.stopLoad();
    window.clearInterval(previewKeepAlive);
    previewKeepAliveRequest?.abort();
    previewKeepAliveRequest = null;
    cancelAnimationFrame(previewAnimation);
}

function disposeRangePreview() {
    pauseRangePreview();
    previewHls?.destroy();
    previewHls = null;
    if (rangeVideo.value?.hasAttribute('src')) {
        rangeVideo.value.removeAttribute('src');
        rangeVideo.value.load();
    }
    isPreviewVisible.value = false;
}

function updateRangePosition() {
    const video = rangeVideo.value;
    if (!previewPlaying.value || video === null || video.seeking || !isPreviewVisible.value) return;
    const time = Math.min(video.currentTime, previewEnd);
    playheadMs.value = Math.round(time * 1000);
    timeline.value?.center(playheadMs.value);
    if (video.currentTime >= previewEnd) pauseRangePreview();
}

function onPreviewPlaying() {
    if (!previewPlaying.value) return;
    isPreviewVisible.value = true;
    isPreviewLoading.value = false;
    clearFramePreview();
    displayedFrame.value = null;
    const tick = () => {
        updateRangePosition();
        if (previewPlaying.value) previewAnimation = requestAnimationFrame(tick);
    };
    cancelAnimationFrame(previewAnimation);
    tick();
}

function onPreviewPause() {
    // ソース切り替え前にキューへ入った pause イベントを、新しい再生に適用しない
    if (rangeVideo.value?.paused) pauseRangePreview();
}

function onPreviewWaiting() {
    if (previewPlaying.value) isPreviewLoading.value = true;
}

function onPreviewError() {
    if (!previewPlaying.value) return;
    if (isPreviewVisible.value) copyPreviewImage(rangeVideo.value);
    disposeRangePreview();
    previewError.value = true;
    Message.error('範囲プレビューを再生できませんでした。');
}

function preview() {
    if (previewPlaying.value) {
        pauseRangePreview();
        return;
    }
    const video = rangeVideo.value;
    if (range.value === null || video === null) return;
    previewError.value = false;
    clearFramePreview();
    const [start, end] = range.value.map((ms) => ms / 1000);
    // 同じ番号のセグメントでも、別のキーフレームからエンコードを開始すると音声・映像の先頭 PTS が異なる。
    // 再生を続けるために取得が必要なら、以前の MediaSource に別の時刻基準のデータを追加せず、新しいセッションを使う。
    const fullyBuffered = previewHls !== null && Array.from({length: video.buffered.length}, (_, index) => index)
        .some((index) => video.buffered.start(index) <= start && end <= video.buffered.end(index));
    if (isPreviewVisible.value) copyPreviewImage(video);
    if (!fullyBuffered) disposeRangePreview();
    isPreviewVisible.value = false;
    previewEnd = end;
    previewPlaying.value = true;
    isPreviewLoading.value = true;
    const run = ++previewRun;
    if (fullyBuffered) {
        video.currentTime = start;
    } else {
        startRangeStream(video, start);
    }
    playheadMs.value = Math.round(start * 1000);
    timeline.value?.center(playheadMs.value);
    void video.play().catch(() => { if (run === previewRun) onPreviewError(); });
}

function startRangeStream(video: HTMLVideoElement, start: number) {
    const path = `/streams/video/${props.program.id}/360p`;
    // 元の視聴セッションと独立させ、既存の HLS と 360p プロファイルで必要なセグメントだけ取得する
    const query = `session_id=clip-preview-${crypto.randomUUID()}`;
    const url = `${Utils.api_base_url}${path}/playlist?${query}`;
    if (Hls.isSupported()) {
        const hls = new Hls({startPosition: start, maxBufferLength: 4, maxMaxBufferLength: 6, backBufferLength: 12});
        previewHls = hls;
        hls.on(Hls.Events.ERROR, (_, error) => {
            if (previewHls === hls && error.fatal) onPreviewError();
        });
        hls.loadSource(url);
        hls.attachMedia(video);
    } else {
        video.src = `${url}#t=${start}`;
    }
    const controller = new AbortController();
    previewKeepAliveRequest = controller;
    previewKeepAlive = window.setInterval(() => {
        void APIClient.put(`${path}/keep-alive?${query}`, undefined, {signal: controller.signal});
    }, 5000);
}

function copyPreviewImage(video: HTMLVideoElement | null): boolean {
    const canvas = previewCanvas.value;
    if (video === null || canvas === null || video.readyState < 2 || video.videoWidth === 0 || video.seeking) return false;
    const context = canvas.getContext('2d');
    if (context === null) return false;
    const scale = Math.min(canvas.width / video.videoWidth, canvas.height / video.videoHeight);
    const width = scale * video.videoWidth;
    const height = scale * video.videoHeight;
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.drawImage(video, (canvas.width - width) / 2, (canvas.height - height) / 2, width, height);
    return true;
}

// 通常プレイヤーの映像と時刻を編集開始時に一度だけ参照する
watch(isShown, async (shown, _, onCleanup) => {
    if (!shown) {
        showCompletedClips.value = false;
        return;
    }
    const openingPosition = props.getPlaybackPosition();
    playheadMs.value = Math.max(0, Math.min(durationMs.value, Math.round((openingPosition ?? 0) * 1000)));
    previewError.value = false;
    let closed = false;
    onCleanup(() => {
        closed = true;
        clearFramePreview();
        displayedFrame.value = null;
        disposeRangePreview();
        const canvas = previewCanvas.value;
        canvas?.getContext('2d')?.clearRect(0, 0, canvas.width, canvas.height);
    });
    await nextTick();
    if (!closed && !copyPreviewImage(props.getPreviewVideo()) && frameRequest === null && !previewPlaying.value) {
        void stepFrame(0);
    }
});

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
                    if (clip.state === 'Completed') {
                        Message.success('MP4の書き出しが完了しました。');
                        saveClipHeading.value = 'MP4の書き出しが完了しました';
                        saveClip.value = clip;
                    }
                    if (clip.state === 'Failed') Message.error(VideoClips.getFailureMessage(clip));
                    if (clip.state === 'Cancelled') Message.info('書き出しをキャンセルしました。');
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
    saveClip.value = null;
});
onBeforeUnmount(() => { isMounted = false; });

async function startClip() {
    if (range.value === null || isStarting.value || hasActiveClip.value) return;
    const token = Utils.getAccessToken();
    const [start, end] = range.value;
    pauseRangePreview();
    isStarting.value = true;
    try {
        const clip = await VideoClips.create(props.program.id, {
            start_position_ms: start,
            end_position_ms: end,
            start_frame: startFrame.value,
            end_frame: endFrame.value,
            quality: quality.value,
            filename: filename.value.trim() || undefined,
        });
        if (!isCurrentAccount(token)) return;
        clipsRevision++;
        clips.value = [clip, ...clips.value.filter((item) => item.id !== clip.id)];
        Message.info('MP4の書き出しを開始しました。');
        refreshKey.value++;
    } catch (error) {
        if (isCurrentAccount(token)) showError(error, '書き出しを開始できませんでした。');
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
        if (isCurrentAccount(token)) showError(error, '書き出しをキャンセルできませんでした。');
    } finally {
        pendingClipId.value = null;
    }
}

</script>
<style lang="scss" scoped>


.clip-setting-button {
    height: 32px;
}

// スマホでは余白を詰め、ダイアログの本文が見える高さを確保する
@mixin clip-dialog-compact {
    :global(.v-dialog .clip-dialog.v-overlay__content) {
        --clip-left: max(12px, env(safe-area-inset-left));
        --clip-right: max(12px, env(safe-area-inset-right));
        margin-block: 12px !important;
        margin-inline: var(--clip-left) var(--clip-right) !important;
        width: calc(100% - var(--clip-left) - var(--clip-right)) !important;
        max-height: calc(100% - 24px);
    }

    .clip-dialog__card {
        position: relative;
        top: var(--clip-viewport-offset, 0px);
        max-height: calc(100vh - 24px);
        max-height: calc(var(--clip-viewport-height, 100dvh) - 24px
            - env(safe-area-inset-top) - env(safe-area-inset-bottom));
    }

    .clip-dialog__title {
        padding-top: 12px !important;
    }

    .clip-dialog__body {
        padding-inline: 12px !important;
    }

    .clip-dialog__program,
    .clip-editor {
        margin-bottom: 8px !important;
    }

    .clip-setting-button {
        height: 44px;
    }

    .clip-dialog__actions {
        padding: 4px 12px 8px !important;
    }
}

@include smartphone-vertical {
    @include clip-dialog-compact;
}

@include smartphone-horizontal {
    @include clip-dialog-compact;
}

.clip-dialog__body {
    min-height: 0;
    scroll-padding-block: 8px;
}

.clip-boundaries,
.clip-save-settings {
    display: grid;
    gap: 8px;
}

.clip-boundaries {
    grid-template-columns: repeat(2, minmax(0, 1fr));

    @media (max-width: 359px) {
        grid-template-columns: minmax(0, 1fr);
    }

    &__field {
        min-width: 0;
    }

    @include smartphone-vertical {
        &__actions .v-btn {
            min-width: 44px;
            padding-inline: 4px;
            letter-spacing: normal;
        }

        @media (min-width: 360px) {
            &__actions {
                flex-wrap: nowrap !important;
            }

            &__seek-label {
                display: none;
            }
        }
    }
}

.clip-save-settings {
    grid-template-columns: minmax(120px, 1fr) minmax(0, 2fr);

    @include smartphone-vertical {
        :deep(.v-select .v-field) {
            --v-field-padding-start: 8px;
            --v-field-padding-end: 8px;
        }
    }
}

.clip-export-list {
    overflow-anchor: none;
}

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

    &__playback {
        width: min(100%, 280px);

        .v-btn {
            flex: 1 1 0;
            min-width: 0;
        }

        .v-btn:nth-child(2) {
            flex-grow: 1.5;
        }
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

    &__frame {
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
        object-fit: contain;
        background: #000;
    }

    &__overlay {
        position: absolute;
        inset: 0;
        display: grid;
        place-content: center;
        justify-items: center;
        gap: 4px;
        background: rgb(0 0 0 / 55%);
        pointer-events: none;
    }
}

.clip-job-details {
    min-width: 0;
    overflow-wrap: anywhere;
}

</style>
