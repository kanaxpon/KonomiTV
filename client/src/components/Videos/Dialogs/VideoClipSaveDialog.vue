<template>
    <v-dialog :model-value="clip !== null" max-width="480" scrollable @update:model-value="close">
        <v-card v-if="clip !== null">
            <v-card-title class="text-center text-wrap pt-6 font-weight-bold">{{heading}}</v-card-title>
            <v-card-text class="pt-2 pb-0">
                <v-sheet color="background-lighten-1" rounded="lg" class="pa-3">
                    <div class="font-weight-bold mb-1 text-break">{{clip.filename}}</div>
                    <div class="text-body-2">
                        {{VideoClips.formatPosition(clip.duration_ms ?? clip.end_position_ms - clip.start_position_ms)}}
                        <template v-if="clip.file_size !== null"> · {{Utils.formatBytes(clip.file_size)}}</template>
                    </div>
                    <p v-if="clip.expires_at !== null" class="text-body-2 text-text-darken-1 mt-2 mb-0">
                        {{dayjs(clip.expires_at).format('YYYY/MM/DD HH:mm')}} にサーバーから自動削除されます。
                    </p>
                </v-sheet>
                <div class="d-flex flex-column ga-2 mt-4">
                    <v-btn v-if="isHTTPS" color="secondary" variant="flat" height="40" :loading="action === 'download'"
                        :disabled="action !== null" @click="download">
                        <Icon icon="fluent:arrow-download-16-filled" width="18px" height="18px" />
                        <span class="ml-1">MP4 をダウンロード</span>
                    </v-btn>
                    <v-btn v-else :href="httpsURL" color="secondary" variant="flat" height="40">
                        <Icon icon="fluent:lock-closed-16-regular" width="18px" height="18px" />
                        <span class="ml-1">HTTPS で開いてダウンロード</span>
                    </v-btn>
                    <v-btn v-if="showShare" color="background-lighten-1" variant="flat" height="40"
                        :loading="action === 'share'" :disabled="preparedFile === null || action !== null"
                        @click="share">
                        <Icon icon="fluent:share-16-regular" width="18px" height="18px" />
                        <span class="ml-1">{{action === 'prepare' ? '共有ファイルを準備中…' : '共有シートを開く'}}</span>
                    </v-btn>
                </div>
                <p v-if="showShare" class="mt-3 mb-0 text-body-2 text-text-darken-1">
                    写真へのビデオ保存、ファイルへの保存、AirDrop などは、共有シートで選べる項目を使います。
                </p>
                <p v-else class="mt-3 mb-0 text-body-2 text-text-darken-1">
                    iPhone で写真に保存する場合は、ダウンロード後に「ファイル」で動画を開き、共有から「ビデオを保存」を選んでください。
                </p>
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
    heading: 'MP4 の保存',
    showLibraryLink: false,
});
const clip = defineModel<IVideoClip | null>({required: true});
const preparedFile = shallowRef<File | null>(null);
const action = ref<'download' | 'prepare' | 'share' | null>(null);
const isHTTPS = location.protocol === 'https:';
const httpsURL = location.href.replace(/^http:/, 'https:');
// 共有のためのバッファは端末で一件だけ保持する。大きいファイルは通常の添付ダウンロードへ案内する
const maxShareBytes = 64 * 1024 ** 2;
let request: AbortController | null = null;
const canPrepareShare = computed(() => {
    const current = clip.value;
    return current !== null && current.file_size !== null && current.file_size <= maxShareBytes
        && isHTTPS && isSecureContext && typeof navigator.share === 'function' && typeof navigator.canShare === 'function'
        && navigator.canShare({files: [new File([], current.filename, {type: 'video/mp4'})]});
});
const showShare = computed(() => action.value === 'prepare' || preparedFile.value !== null);

function reset() {
    request?.abort();
    request = null;
    preparedFile.value = null;
    action.value = null;
}
watch(clip, () => {
    reset();
    // ダイアログを開いた時点で取得し、共有ボタンの操作に通信待ちを持ち込まない
    if (canPrepareShare.value) void prepareShare();
}, {immediate: true});
onBeforeUnmount(reset);

function close(open: boolean) {
    if (!open) clip.value = null;
}

async function download() {
    const current = clip.value;
    if (current === null || action.value !== null || !isHTTPS) return;
    const token = Utils.getAccessToken();
    const controller = new AbortController();
    request = controller;
    action.value = 'download';
    try {
        const url = await VideoClips.authorizeDownload(current, controller.signal);
        if (controller.signal.aborted || clip.value !== current || token !== Utils.getAccessToken()) return;
        const link = document.createElement('a');
        link.href = url;
        link.download = current.filename;
        link.click();
    } catch (error) {
        if (!controller.signal.aborted) Message.error(error instanceof Error ? error.message : 'ダウンロードできませんでした。');
    } finally {
        if (request === controller) {
            request = null;
            action.value = null;
        }
    }
}

async function prepareShare() {
    const current = clip.value;
    if (current === null || !canPrepareShare.value || action.value !== null) return;
    const token = Utils.getAccessToken();
    const controller = new AbortController();
    request = controller;
    action.value = 'prepare';
    try {
        const url = await VideoClips.authorizeDownload(current, controller.signal);
        if (controller.signal.aborted || clip.value !== current || token !== Utils.getAccessToken()) return;
        const response = await fetch(url, {credentials: 'same-origin', signal: controller.signal});
        const size = Number(response.headers.get('Content-Length'));
        if (!response.ok || size <= 0 || size !== current.file_size || size > maxShareBytes) {
            controller.abort();
            Message.error('動画を共有できませんでした。通常のダウンロードをお使いください。');
            return;
        }
        const body = await response.blob();
        if (controller.signal.aborted || clip.value !== current || token !== Utils.getAccessToken()) return;
        if (body.size !== size) {
            Message.error('動画を共有できませんでした。通常のダウンロードをお使いください。');
            return;
        }
        const file = new File([body], current.filename, {type: 'video/mp4'});
        if (!navigator.canShare({files: [file]})) {
            Message.warning('この動画は共有に対応していません。通常のダウンロードをお使いください。');
            return;
        }
        preparedFile.value = file;
    } catch {
        if (!controller.signal.aborted) Message.error('動画を共有する準備ができませんでした。');
    } finally {
        if (request === controller) {
            request = null;
            action.value = null;
        }
    }
}

async function share() {
    const file = preparedFile.value;
    if (action.value !== null || file === null) return;
    action.value = 'share';
    try {
        // 共有ボタンのクリック直後に呼び、先行するネットワーク待ちでユーザー操作の有効性を失わないようにする
        await navigator.share({files: [file]});
    } catch (error) {
        const cancelled = error instanceof DOMException && error.name === 'AbortError';
        if (!cancelled && preparedFile.value === file) Message.error('共有シートを開けませんでした。');
    } finally {
        if (preparedFile.value === file) action.value = null;
    }
}

</script>
