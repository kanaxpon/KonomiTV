<template>
    <v-dialog :model-value="clip !== null" max-width="480" scrollable @update:model-value="close">
        <v-card v-if="clip !== null">
            <v-card-title class="text-center text-wrap pt-6 font-weight-bold">{{heading}}</v-card-title>
            <v-card-text class="pt-2 pb-0">
                <v-sheet color="background-lighten-1" rounded="lg" class="pa-3">
                    <div class="font-weight-bold mb-1 text-break">{{clip.filename}}</div>
                    <div class="text-body-2 text-break">{{clip.program_title}}</div>
                    <div class="text-body-2 mt-1">
                        {{VideoClips.formatPosition(clip.duration_ms ?? clip.end_position_ms - clip.start_position_ms)}}
                        <template v-if="clip.file_size !== null"> · {{formatSize(clip.file_size)}}</template>
                    </div>
                    <p v-if="clip.expires_at !== null" class="text-body-2 text-text-darken-1 mt-2 mb-0">
                        保存期限 {{dayjs(clip.expires_at).format('YYYY/MM/DD HH:mm')}}
                    </p>
                </v-sheet>
                <div class="clip-save-actions d-flex flex-column ga-2 mt-4">
                    <template v-if="preparedFile !== null">
                        <v-btn :href="fileURL" :download="preparedFile.name" color="secondary" variant="flat" height="40"
                            :disabled="isSharing">
                            <Icon icon="fluent:arrow-download-16-filled" width="18px" height="18px" />
                            <span class="ml-1">MP4ファイルを保存</span>
                        </v-btn>
                        <v-btn v-if="canShareFile" color="background-lighten-1" variant="flat" height="40"
                            :loading="isSharing" @click="share">
                            <Icon icon="fluent:share-16-regular" width="18px" height="18px" />
                            <span class="ml-1">{{isAppleMobile ? '共有・写真アプリに保存' : '動画を共有'}}</span>
                        </v-btn>
                        <p v-if="canShareFile && isAppleMobile" class="text-body-2 text-text-darken-1 mb-0">
                            写真やファイルへの保存は、OSの共有メニューから選べます。
                        </p>
                    </template>
                    <template v-else-if="isDownloading && canBuffer">
                        <div class="text-body-2" role="status">動画をダウンロード中…</div>
                        <v-progress-linear color="secondary" rounded :indeterminate="transferSize === null"
                            :model-value="transferSize === null ? 0 : received / transferSize * 100"
                            aria-label="ダウンロードの進捗" />
                        <div class="text-body-2 text-text-darken-1">
                            {{formatSize(received)}}
                            <template v-if="clip.file_size !== null"> / {{formatSize(clip.file_size)}}</template>
                        </div>
                        <v-btn variant="text" color="text" height="40" @click="cancelDownload">
                            <Icon icon="fluent:dismiss-16-filled" width="18px" height="18px" />
                            <span class="ml-1">ダウンロードをキャンセル</span>
                        </v-btn>
                    </template>
                    <template v-else>
                        <v-btn v-if="isHTTPS" color="secondary" variant="flat" height="40"
                            :loading="isDownloading" :disabled="isDownloading" @click="download">
                            <Icon icon="fluent:arrow-download-16-filled" width="18px" height="18px" />
                            <span class="ml-1">{{downloadError === null ? 'ダウンロード' : '再試行'}}
                                <template v-if="clip.file_size !== null">（{{formatSize(clip.file_size)}}）</template>
                            </span>
                        </v-btn>
                        <v-btn v-else :href="httpsURL" color="secondary" variant="flat" height="40">
                            <Icon icon="fluent:lock-closed-16-regular" width="18px" height="18px" />
                            <span class="ml-1">HTTPSで開く</span>
                        </v-btn>
                        <p v-if="downloadError !== null" class="text-body-2 text-error mb-0" role="alert">{{downloadError}}</p>
                        <p class="text-body-2 text-text-darken-1 mb-0">
                            モバイル回線では、ファイルサイズ分の通信量がかかります。
                        </p>
                        <p v-if="isHTTPS && !canBuffer" class="text-body-2 text-text-darken-1 mb-0">
                            進捗はブラウザーのダウンロード一覧で確認できます。
                            <template v-if="isAppleMobile">
                                写真に保存するには、「ファイル」で動画を開き、共有から「ビデオを保存」を選びます。
                            </template>
                        </p>
                    </template>
                </div>
            </v-card-text>
            <v-card-actions class="pt-4 px-6 pb-6 flex-wrap">
                <v-btn v-if="showLibraryLink" to="/videos/clips/" color="text" variant="text" @click="close(false)">
                    <Icon icon="fluent:filmstrip-16-regular" width="18px" height="18px" />
                    <span class="ml-1">切り抜き一覧</span>
                </v-btn>
                <v-spacer />
                <v-btn color="text" variant="text" @click="close(false)">
                    <Icon icon="fluent:dismiss-16-filled" width="18px" height="18px" />
                    <span class="ml-1">閉じる</span>
                </v-btn>
            </v-card-actions>
        </v-card>
    </v-dialog>
</template>
<script setup lang="ts">

import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';

import Message from '@/message';
import VideoClips, { type IVideoClip } from '@/services/VideoClips';
import Utils, { dayjs } from '@/utils';

withDefaults(defineProps<{heading?: string; showLibraryLink?: boolean}>(), {
    heading: '切り抜き動画を保存',
    showLibraryLink: false,
});
const clip = defineModel<IVideoClip | null>({required: true});
const preparedFile = shallowRef<File | null>(null);
const fileURL = ref<string>();
const isDownloading = ref(false);
const isSharing = ref(false);
const canShareFile = ref(false);
const downloadError = ref<string | null>(null);
const received = ref(0);
const transferSize = ref<number | null>(null);
const isHTTPS = location.protocol === 'https:';
const httpsURL = location.href.replace(/^http:/, 'https:');
const isAppleMobile = /iPhone|iPad|iPod/i.test(navigator.userAgent)
    || (/Macintosh/i.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
// 共有用には端末で一件のみ保持し、大容量・共有非対応の動画はブラウザーの添付ダウンロードに任せる
const maxShareBytes = 64 * 1024 ** 2;
const downloadIdleTimeout = 30_000;
let request: AbortController | null = null;
const canBuffer = computed(() => {
    const current = clip.value;
    return current !== null && current.file_size !== null && current.file_size > 0 && current.file_size <= maxShareBytes
        && isHTTPS && isSecureContext && typeof navigator.share === 'function' && typeof navigator.canShare === 'function'
        && navigator.canShare({files: [new File([], current.filename, {type: 'video/mp4'})]});
});

function formatSize(bytes: number): string {
    return Utils.formatBytes(bytes).replace(/([A-Z]+)$/, ' $1');
}

function cancelDownload() {
    request?.abort();
    request = null;
    isDownloading.value = false;
    received.value = 0;
    transferSize.value = null;
}

function reset() {
    cancelDownload();
    if (fileURL.value !== undefined) URL.revokeObjectURL(fileURL.value);
    fileURL.value = undefined;
    preparedFile.value = null;
    canShareFile.value = false;
    isSharing.value = false;
    downloadError.value = null;
}

watch(clip, reset, {flush: 'sync'});
onBeforeUnmount(reset);

function close(open: boolean) {
    if (!open) clip.value = null;
}

async function download() {
    const current = clip.value;
    if (current === null || isDownloading.value || preparedFile.value !== null || !isHTTPS) return;
    const buffered = canBuffer.value;
    const token = Utils.getAccessToken();
    const controller = new AbortController();
    request = controller;
    downloadError.value = null;
    received.value = 0;
    transferSize.value = null;
    isDownloading.value = true;

    let idleTimer: number | undefined;
    const resetIdleTimeout = () => {
        window.clearTimeout(idleTimer);
        idleTimer = window.setTimeout(() => controller.abort(new DOMException('Download timed out', 'TimeoutError')), downloadIdleTimeout);
    };
    const isCurrentDownload = () => request === controller && clip.value === current && token === Utils.getAccessToken();

    try {
        resetIdleTimeout();
        const url = await VideoClips.authorizeDownload(current, controller.signal);
        controller.signal.throwIfAborted();
        if (!isCurrentDownload()) return;

        if (!buffered) {
            const link = document.createElement('a');
            link.href = url;
            link.download = current.filename;
            link.click();
            return;
        }

        const response = await fetch(url, {credentials: 'same-origin', signal: controller.signal});
        if (!response.ok || response.body === null) throw new Error('動画をダウンロードできませんでした。');
        const length = response.headers.get('Content-Length');
        if (length !== null) {
            const size = Number(length);
            if (!Number.isSafeInteger(size) || size !== current.file_size || size > maxShareBytes) {
                throw new Error('ファイルサイズが変わりました。一覧を更新してください。');
            }
            transferSize.value = size;
        }

        // Content-Length が無い応答でも受信サイズを監視し、上限を超えるデータを蓄積しない
        const parts: BlobPart[] = [];
        const reader = response.body.getReader();
        try {
            resetIdleTimeout();
            for (;;) {
                const {value, done} = await reader.read();
                controller.signal.throwIfAborted();
                if (!isCurrentDownload()) return;
                if (done) break;
                resetIdleTimeout();
                const size = received.value + value.byteLength;
                if (size > maxShareBytes || (current.file_size !== null && size > current.file_size)) {
                    throw new Error('ファイルサイズが変わりました。一覧を更新してください。');
                }
                parts.push(value);
                received.value = size;
            }
        } finally {
            reader.releaseLock();
        }

        if (received.value !== current.file_size) throw new Error('ダウンロードが途中で終了しました。再試行してください。');
        const file = new File(parts, current.filename, {type: 'video/mp4'});
        preparedFile.value = file;
        fileURL.value = URL.createObjectURL(file);
        canShareFile.value = navigator.canShare({files: [file]});
    } catch (error) {
        if (!isCurrentDownload()) return;
        if (controller.signal.aborted) {
            if (controller.signal.reason instanceof DOMException && controller.signal.reason.name === 'TimeoutError') {
                downloadError.value = '通信がタイムアウトしました。再試行してください。';
            }
        } else {
            downloadError.value = error instanceof TypeError
                ? '通信が中断されました。接続を確認して再試行してください。'
                : error instanceof Error ? error.message : 'ダウンロードできませんでした。再試行してください。';
        }
    } finally {
        window.clearTimeout(idleTimer);
        controller.abort();
        if (request === controller) {
            request = null;
            isDownloading.value = false;
        }
    }
}

async function share() {
    const file = preparedFile.value;
    if (isSharing.value || file === null || !canShareFile.value) return;
    isSharing.value = true;
    try {
        // クリックハンドラーから直接呼び、共有に必要なユーザー操作を維持する
        await navigator.share({files: [file]});
    } catch (error) {
        const cancelled = error instanceof DOMException && error.name === 'AbortError';
        if (!cancelled && preparedFile.value === file) Message.error('共有メニューを開けませんでした。');
    } finally {
        if (preparedFile.value === file) isSharing.value = false;
    }
}

</script>

<style lang="scss" scoped>

.clip-save-actions {
    min-height: 120px;
}

</style>
