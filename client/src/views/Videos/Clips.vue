<template>
    <div class="route-container">
        <HeaderBar />
        <main>
            <Navigation />
            <div class="d-flex flex-column w-100 video-clips-page__wrapper">
                <SPHeaderBar />
                <div class="video-clips-page">
                    <Breadcrumbs :crumbs="[
                        {name: 'ホーム', path: '/'},
                        {name: 'ビデオをみる', path: '/videos/'},
                        {name: '切り抜き一覧', path: '/videos/clips/', disabled: true},
                    ]" />
                    <div class="video-clips-page__heading">
                        <div class="video-clips-page__header d-flex align-center ga-1">
                            <v-btn to="/videos/" icon variant="text" size="44" color="text"
                                class="video-clips-page__back" aria-label="ビデオをみるに戻る">
                                <Icon icon="fluent:chevron-left-20-regular" width="20px" />
                            </v-btn>
                            <h2 class="video-clips-page__title text-no-wrap">切り抜き一覧</h2>
                            <span v-if="library !== null" class="video-clips-page__count text-caption text-text-darken-1 text-no-wrap" role="status">
                                {{selectionMode ? `${selectedIds.length}件選択中` : `${library.clips.length}件`}}
                            </span>
                            <v-spacer />
                            <v-btn variant="text" color="text" icon size="44" :loading="isLoading" aria-label="更新"
                                v-ftooltip.bottom="'更新'" @click="refresh">
                                <Icon icon="fluent:arrow-clockwise-16-regular" width="19px" />
                            </v-btn>
                        </div>
                        <div v-if="library !== null && !requiresLogin && loadError === null && !selectionMode" class="video-clips-page__toolbar d-flex align-center ga-1 mb-2">
                            <span class="video-clips-page__capacity text-body-2 mr-auto">
                                合計 <span class="text-no-wrap">{{VideoClips.formatSize(library.total_size)}}</span>
                            </span>
                            <v-btn variant="text" color="text" height="44" class="px-1 video-clips-page__select"
                                :disabled="selectableIds.length === 0" @click="selectionMode = true">選択</v-btn>
                            <v-select v-model="sortOrder" :items="sortOptions" aria-label="並び替え"
                                class="video-clips-page__sort" color="primary" bg-color="background-lighten-1"
                                variant="solo" rounded="lg" density="comfortable" hide-details />
                        </div>
                        <div v-else-if="selectionMode && !requiresLogin && loadError === null" class="video-clips-page__toolbar d-flex align-center ga-1 mb-2">
                            <v-spacer />
                            <v-btn variant="text" color="text" height="44" class="px-2"
                                :disabled="selectableIds.length === 0" @click="toggleAllSelected">
                                {{allSelected ? '選択解除' : 'すべて選択'}}
                            </v-btn>
                            <v-btn variant="text" color="text" height="44" class="px-2" @click="exitSelection">キャンセル</v-btn>
                            <v-btn variant="text" color="error" height="44" class="px-2" :disabled="selectedIds.length === 0"
                                @click="confirmIds = [...selectedIds]">
                                <Icon icon="fluent:delete-16-regular" width="18px" />
                                <span class="ml-1">削除</span>
                            </v-btn>
                        </div>
                    </div>
                    <v-alert v-if="requiresLogin" color="warning" variant="tonal">
                        切り抜きを管理するにはログインしてください。
                        <v-btn to="/login/" variant="text" color="text">ログイン</v-btn>
                    </v-alert>
                    <v-alert v-else-if="loadError !== null" color="error" variant="tonal">{{loadError}}</v-alert>
                    <v-sheet v-else-if="library !== null" color="background-lighten-1" rounded="lg" class="overflow-hidden">
                        <p v-if="library.clips.length === 0" class="text-body-2 text-center text-text-darken-1 pa-6">
                            まだ切り抜きがありません。録画再生画面からMP4に書き出せます。
                        </p>
                        <VideoClipCard v-for="item in sortedClips" :key="item.id" :clip="item"
                            :selection-mode="selectionMode" :selected="selectedIds.includes(item.id)" class="video-clips-page__item"
                            @update:selected="selectClip(item.id, $event)" @save="saveClip = item"
                            @play="playClip = item" @details="detailsClip = item" @remove="confirmIds = [item.id]" />
                    </v-sheet>
                    <v-progress-linear v-else-if="isLoading" indeterminate color="secondary" />
                </div>
            </div>
        </main>
        <VideoClipSaveDialog v-model="saveClip" />
        <v-dialog :model-value="playClip !== null" max-width="800"
            @update:model-value="(shown) => { if (!shown) playClip = null; }">
            <v-card>
                <v-card-title class="text-center text-wrap pt-6 font-weight-bold">
                    <span v-html="ProgramUtils.decorateProgramInfo({title: playClip?.program_title || '切り抜き動画'}, 'title')"></span>
                </v-card-title>
                <v-card-text class="pt-2 pb-0">
                    <video v-if="playbackURL" ref="playbackVideo" :src="playbackURL" class="video-clips-page__player rounded"
                        controls playsinline preload="metadata" aria-label="切り抜き動画"
                        @error="playbackError = '動画を読み込めませんでした。削除済みの場合は一覧を更新してください。'"></video>
                    <v-alert v-if="playbackError" color="error" variant="tonal">{{playbackError}}</v-alert>
                    <v-progress-linear v-else-if="!playbackURL" indeterminate color="secondary" />
                </v-card-text>
                <v-card-actions class="pt-4 px-6 pb-6">
                    <v-spacer />
                    <v-btn variant="text" color="text" @click="playClip = null">
                        <Icon icon="fluent:dismiss-16-filled" width="18px" />
                        <span class="ml-1">閉じる</span>
                    </v-btn>
                </v-card-actions>
            </v-card>
        </v-dialog>
        <v-dialog :model-value="detailsClip !== null" max-width="480" scrollable
            @update:model-value="(shown) => { if (!shown) detailsClip = null; }">
            <v-card>
                <v-card-title class="d-flex justify-center pt-6 font-weight-bold">ファイル情報</v-card-title>
                <v-card-text v-if="detailsClip" class="pt-2 pb-0 text-break">
                    <div class="text-caption text-text-darken-1">
                        {{detailsClip.custom_filename ? '指定したファイル名' : 'ファイル名'}}
                    </div>
                    <div>{{detailsClip.filename}}</div>
                    <div class="mt-2">
                        MP4 · {{VideoClips.formatQuality(detailsClip.quality)}}
                        <template v-if="detailsClip.file_size !== null"> · {{VideoClips.formatSize(detailsClip.file_size)}}</template>
                    </div>
                    <div class="mt-2">
                        範囲：{{VideoClips.formatPosition(detailsClip.start_position_ms)}} –
                        {{VideoClips.formatPosition(detailsClip.end_position_ms)}}
                    </div>
                    <div>再生時間：{{VideoClips.formatPosition(detailsClip.duration_ms ?? detailsClip.end_position_ms - detailsClip.start_position_ms)}}</div>
                    <div v-if="detailsClip.completed_at">
                        書き出し日時：{{dayjs(detailsClip.completed_at).format('YYYY/MM/DD HH:mm:ss')}}
                    </div>
                    <div v-if="detailsClip.state === 'Completed' && detailsClip.expires_at">
                        保存期限：{{dayjs(detailsClip.expires_at).format('YYYY/MM/DD HH:mm:ss')}}
                    </div>
                </v-card-text>
                <v-card-actions class="pt-4 px-6 pb-6">
                    <v-spacer />
                    <v-btn variant="text" color="text" @click="detailsClip = null">
                        <Icon icon="fluent:dismiss-16-filled" width="18px" />
                        <span class="ml-1">閉じる</span>
                    </v-btn>
                </v-card-actions>
            </v-card>
        </v-dialog>
        <v-dialog :model-value="confirmIds.length > 0" :persistent="isDeleting" max-width="440"
            @update:model-value="(shown) => { if (!shown) confirmIds = []; }">
            <v-card>
                <v-card-title class="d-flex justify-center pt-6 font-weight-bold">切り抜き動画を削除</v-card-title>
                <v-card-text class="pt-2 pb-0">
                    サーバーの切り抜き動画 {{confirmIds.length}} 件を削除します。
                    元の録画や端末にダウンロード済みの動画は削除されません。
                </v-card-text>
                <v-card-actions class="pt-4 px-6 pb-6">
                    <v-spacer />
                    <v-btn variant="text" color="text" :disabled="isDeleting" @click="confirmIds = []">
                        <Icon icon="fluent:dismiss-16-filled" width="18px" />
                        <span class="ml-1">キャンセル</span>
                    </v-btn>
                    <v-btn variant="flat" color="error" height="40" :loading="isDeleting" @click="remove">
                        <Icon icon="fluent:delete-16-regular" width="18px" />
                        <span class="ml-1">削除</span>
                    </v-btn>
                </v-card-actions>
            </v-card>
        </v-dialog>
    </div>
</template>
<script setup lang="ts">

import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';

import Breadcrumbs from '@/components/Breadcrumbs.vue';
import HeaderBar from '@/components/HeaderBar.vue';
import Navigation from '@/components/Navigation.vue';
import SPHeaderBar from '@/components/SPHeaderBar.vue';
import VideoClipSaveDialog from '@/components/Videos/Dialogs/VideoClipSaveDialog.vue';
import VideoClipCard from '@/components/Videos/VideoClipCard.vue';
import Message from '@/message';
import VideoClips, { type IVideoClip } from '@/services/VideoClips';
import useUserStore from '@/stores/UserStore';
import Utils, { dayjs } from '@/utils';
import { ProgramUtils } from '@/utils/ProgramUtils';

const userStore = useUserStore();
const library = ref<Awaited<ReturnType<typeof VideoClips.listLibrary>> | null>(null);
const requiresLogin = ref(false);
const loadError = ref<string | null>(null);
const isLoading = ref(false);
const isDeleting = ref(false);
const selectionMode = ref(false);
const selectableIds = computed(() => library.value?.clips.filter((clip) => clip.state === 'Completed').map((clip) => clip.id) ?? []);
const selectedIds = ref<string[]>([]);
const confirmIds = ref<string[]>([]);
const saveClip = ref<IVideoClip | null>(null);
const detailsClip = ref<IVideoClip | null>(null);
const playClip = ref<IVideoClip | null>(null);
const playbackVideo = ref<HTMLVideoElement | null>(null);
const playbackURL = ref<string | null>(null);
const playbackError = ref<string | null>(null);
const sortOrder = ref<'newest' | 'oldest' | 'size' | 'duration'>('newest');
const sortOptions = [
    {title: '新しい順', value: 'newest'},
    {title: '古い順', value: 'oldest'},
    {title: '容量順', value: 'size'},
    {title: '再生時間順', value: 'duration'},
];

const sortedClips = computed(() => {
    const clips = library.value?.clips ?? [];
    const date = (clip: IVideoClip) => dayjs(clip.completed_at ?? clip.created_at ?? 0).valueOf();
    const duration = (clip: IVideoClip) => clip.duration_ms ?? clip.end_position_ms - clip.start_position_ms;
    return [...clips].sort((a, b) => {
        switch (sortOrder.value) {
            case 'oldest': return date(a) - date(b);
            case 'size': return (b.file_size ?? 0) - (a.file_size ?? 0) || date(b) - date(a);
            case 'duration': return duration(b) - duration(a) || date(b) - date(a);
            default: return date(b) - date(a);
        }
    });
});

const allSelected = computed(() => selectableIds.value.length > 0 && selectedIds.value.length === selectableIds.value.length);

function selectClip(id: string, selected: boolean) {
    if (!selectionMode.value || !selectableIds.value.includes(id)) return;
    if (selected && !selectedIds.value.includes(id)) selectedIds.value = [...selectedIds.value, id];
    else if (!selected) selectedIds.value = selectedIds.value.filter((item) => item !== id);
}

function toggleAllSelected() {
    selectedIds.value = allSelected.value ? [] : [...selectableIds.value];
}

function exitSelection() {
    selectionMode.value = false;
    selectedIds.value = [];
}

watch(playClip, async (clip, _, onCleanup) => {
    if (clip === null) return;
    const controller = new AbortController();
    playbackError.value = null;
    onCleanup(() => {
        controller.abort();
        const video = playbackVideo.value;
        if (video !== null) {
            video.pause();
            video.removeAttribute('src');
            video.load();
        }
        playbackURL.value = null;
    });
    try {
        const url = await VideoClips.authorizePlayback(clip, controller.signal);
        if (!controller.signal.aborted) playbackURL.value = url;
    } catch (error) {
        if (!controller.signal.aborted) {
            playbackError.value = error instanceof Error ? error.message : '動画を再生できませんでした。';
        }
    }
});
let request: AbortController | null = null;
let mounted = true;

async function refresh() {
    request?.abort();
    const token = Utils.getAccessToken();
    requiresLogin.value = token === null;
    if (token === null) {
        library.value = null;
        return;
    }
    const controller = new AbortController();
    request = controller;
    isLoading.value = true;
    loadError.value = null;
    try {
        const updated = await VideoClips.listLibrary(controller.signal);
        if (controller.signal.aborted || token !== Utils.getAccessToken()) return;
        library.value = updated;
        const available = new Set(updated.clips.filter((clip) => clip.state === 'Completed').map((clip) => clip.id));
        selectedIds.value = selectedIds.value.filter((id) => available.has(id));
    } catch (error) {
        if (!controller.signal.aborted) loadError.value = error instanceof Error ? error.message : '一覧を取得できませんでした。';
    } finally {
        if (request === controller) isLoading.value = false;
    }
}

async function remove() {
    if (isDeleting.value || confirmIds.value.length === 0) return;
    const token = Utils.getAccessToken();
    const ids = [...confirmIds.value];
    isDeleting.value = true;
    try {
        const result = await VideoClips.deleteCompleted(ids);
        if (!mounted || token !== Utils.getAccessToken()) return;
        if (result.deleted_ids.length > 0) Message.success(`${result.deleted_ids.length} 件の切り抜きを削除しました。`);
        if (result.unavailable_ids.length > 0) Message.warning('削除できない動画があります。再生・ダウンロード中の動画は終了後に再度お試しください。');
        confirmIds.value = [];
        if (result.unavailable_ids.length === 0) exitSelection();
        await refresh();
    } catch (error) {
        if (mounted && token === Utils.getAccessToken()) {
            Message.error(error instanceof Error ? error.message : '切り抜きを削除できませんでした。');
        }
    } finally {
        isDeleting.value = false;
    }
}

watch(() => userStore.is_logged_in, () => {
    library.value = null;
    exitSelection();
    confirmIds.value = [];
    saveClip.value = null;
    detailsClip.value = null;
    playClip.value = null;
    void refresh();
});
onMounted(refresh);
onBeforeUnmount(() => {
    mounted = false;
    request?.abort();
});

</script>
<style lang="scss" scoped>

.video-clips-page {
    width: 100%;
    max-width: 1000px;
    margin: 0 auto;
    padding: 20px;

    @include smartphone-horizontal {
        padding: 16px 20px;
    }
    @include smartphone-horizontal-short {
        padding: 16px;
    }
    @include smartphone-vertical {
        padding: 8px 8px 20px;
    }

    &__wrapper {
        min-width: 0;
    }

    &__header,
    &__toolbar {
        padding-inline: 8px;
    }

    &__title {
        font-size: 24px;

        @include smartphone-vertical {
            font-size: 20px;
        }
    }

    &__back {
        display: none;

        @include smartphone-vertical {
            display: inline-flex;
            margin-left: -8px;
        }

        @include smartphone-horizontal {
            display: inline-flex;
        }
    }

    &__capacity {
        min-width: 0;
        overflow-wrap: anywhere;
    }

    &__select {
        min-width: 44px;
    }

    &__sort {
        flex: 0 1 168px;
        min-width: 148px;

        :deep(.v-field__input) {
            font-size: 14px;
            padding-block: 6px;
            min-height: unset;
        }

        @include smartphone-vertical-short {
            flex-basis: 148px;

            :deep(.v-field) {
                --v-field-padding-start: 8px;
                --v-field-padding-end: 8px;
            }
        }
    }

    // 録画番組一覧と同じ余白と操作欄の高さで、横幅が十分な場合はヘッダーを 1 行にまとめる。
    @media (width > 960px) {
        &__heading {
            display: flex;
            align-items: center;
            min-height: 64px;
        }

        &__header,
        &__toolbar {
            padding-inline: 0;
            margin-bottom: 0 !important;
        }

        &__header {
            flex: 1 1 auto;
            min-width: 0;
            gap: 0 !important;
        }

        &__title {
            padding: 8px 0 20px;
        }

        &__count {
            margin-left: 12px;
            padding-bottom: 4px;
            font-size: 14px !important;
        }

        &__toolbar {
            flex-shrink: 0;
        }

        &__capacity {
            color: rgb(var(--v-theme-text-darken-1));
        }

        &__sort {
            flex: 0 0 152px;
            margin-left: 12px;

            :deep(.v-field) {
                padding-right: 4px !important;
            }

            :deep(.v-field__input) {
                padding-left: 12px !important;
                padding-right: 0 !important;
            }
        }
    }

    &__player {
        display: block;
        width: 100%;
        max-height: 65dvh;
        background: black;
    }

    &__item + &__item {
        border-top: 1px solid rgb(var(--v-theme-background-lighten-2));

        @media (width > 960px) {
            border-top: 0;
        }
    }

    &__item:not(:last-child)::after {
        @media (width > 960px) {
            position: absolute;
            right: 16px;
            bottom: 0;
            left: 16px;
            border-bottom: 1px solid rgb(var(--v-theme-background-lighten-2));
            content: "";
            pointer-events: none;
        }
    }

}

</style>
