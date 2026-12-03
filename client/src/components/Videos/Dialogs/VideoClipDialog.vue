<template>
    <v-dialog v-model="isShown" max-width="650" scrollable>
        <v-card>
            <v-card-title class="d-flex justify-center pt-6 font-weight-bold">
                録画を切り抜く
            </v-card-title>
            <v-card-text class="pt-2 pb-0">
                <div class="text-body-2 text-text-darken-1 mb-4"
                    v-html="ProgramUtils.decorateProgramInfo(program, 'title')"></div>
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
                <v-range-slider class="mt-3" :model-value="sliderRange" :min="0" :max="durationMs" :step="1"
                    aria-label="切り抜き範囲" color="secondary" hide-details thumb-label @update:model-value="setSliderRange">
                    <template #thumb-label="{modelValue}">{{formatPosition(modelValue)}}</template>
                </v-range-slider>
                <div class="d-flex flex-wrap align-center mt-1">
                    <span v-if="range !== null" class="text-body-2 mr-auto">区間の長さ {{formatPosition(range[1] - range[0])}}</span>
                    <span v-else class="text-body-2 text-error mr-auto">開始位置と終了位置を録画の範囲内で指定してください。</span>
                    <v-btn size="small" variant="text" color="text" @click="resetRange">
                        <Icon icon="fluent:arrow-reset-20-filled" width="16px" />
                        <span class="ml-1">リセット</span>
                    </v-btn>
                    <v-btn size="small" variant="text" color="text" :disabled="range === null" @click="preview">
                        <Icon icon="fluent:play-16-regular" width="16px" />
                        <span class="ml-1">プレビュー</span>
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

import Message from '@/message';
import VideoClips, { type IVideoClip, type VideoClipQuality } from '@/services/VideoClips';
import { type IRecordedProgram } from '@/services/Videos';
import useUserStore from '@/stores/UserStore';
import Utils from '@/utils';
import { ProgramUtils } from '@/utils/ProgramUtils';

const props = defineProps<{
    program: IRecordedProgram;
    getPlaybackPosition: () => number | null;
}>();
const emit = defineEmits<{
    seek: [seconds: number];
    preview: [startSeconds: number, endSeconds: number];
}>();
const isShown = defineModel<boolean>({required: true});
const userStore = useUserStore();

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
const sliderRange = computed(() => {
    const start = parsePosition(startText.value) ?? 0;
    const end = parsePosition(endText.value) ?? durationMs.value;
    return [Math.min(start, end), Math.max(start, end)];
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

function setSliderRange([start, end]: number[]) {
    startText.value = formatPosition(start);
    endText.value = formatPosition(end);
}

function resetRange() {
    const current = Math.round((props.getPlaybackPosition() ?? 0) * 1000);
    const start = Math.max(0, Math.min(current, durationMs.value - 30000));
    setSliderRange([start, Math.min(start + 30000, durationMs.value)]);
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
    if (position !== null) emit('seek', position / 1000);
}

function preview() {
    if (range.value === null) return;
    emit('preview', range.value[0] / 1000, range.value[1] / 1000);
}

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

.clip-job-details {
    min-width: 0;
    overflow-wrap: anywhere;
}

</style>
