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
                    <div class="video-clips-page__header d-flex flex-wrap align-center ga-2">
                        <h2 class="video-clips-page__title mr-auto">切り抜き一覧</h2>
                        <v-btn variant="text" color="text" :loading="isLoading" @click="refresh">
                            <Icon icon="fluent:arrow-clockwise-16-regular" width="18px" />
                            <span class="ml-1">更新</span>
                        </v-btn>
                    </div>
                    <v-alert v-if="requiresLogin" color="warning" variant="tonal">
                        切り抜きを管理するにはログインしてください。
                        <v-btn to="/login/" variant="text" color="text">ログイン</v-btn>
                    </v-alert>
                    <v-alert v-else-if="loadError !== null" color="error" variant="tonal">{{loadError}}</v-alert>
                    <div v-else-if="library !== null">
                        <div class="d-flex align-center flex-wrap ga-2 px-2 mb-3">
                            <span class="text-body-2 mr-auto">生成済み動画の合計 {{Utils.formatBytes(library.total_size)}}</span>
                            <v-btn v-if="selectedIds.length > 0" variant="text" color="error"
                                @click="confirmIds = [...selectedIds]">
                                <Icon icon="fluent:delete-16-regular" width="18px" />
                                <span class="ml-1">{{selectedIds.length}} 件を削除</span>
                            </v-btn>
                        </div>
                        <v-sheet color="background-lighten-1" rounded="lg" class="overflow-hidden">
                            <p v-if="library.clips.length === 0" class="text-body-2 text-center text-text-darken-1 pa-6">
                                まだ切り抜きがありません。録画再生画面から MP4 に変換できます。
                            </p>
                            <article v-for="item in library.clips" :key="item.id" class="video-clips-page__item pa-4">
                                <div class="d-flex align-start ga-2">
                                    <v-checkbox-btn v-if="item.state === 'Completed'" v-model="selectedIds" :value="item.id"
                                        class="flex-grow-0 flex-shrink-0" color="secondary" :aria-label="`${item.filename} を選択`" />
                                    <div class="video-clips-page__details flex-grow-1">
                                        <h3 class="text-body-1 font-weight-bold text-break">{{item.filename}}</h3>
                                        <div class="text-body-2 text-text-darken-1 text-break" v-html="ProgramUtils.decorateProgramInfo({title: item.program_title}, 'title')"></div>
                                        <div class="text-body-2 mt-2">
                                            {{VideoClips.formatPosition(item.start_position_ms)}} – {{VideoClips.formatPosition(item.end_position_ms)}}
                                            <span>（{{VideoClips.formatPosition(item.duration_ms ?? item.end_position_ms - item.start_position_ms)}}）</span>
                                            <span v-if="item.file_size !== null"> · {{Utils.formatBytes(item.file_size)}}</span>
                                        </div>
                                        <div v-if="item.completed_at !== null" class="text-body-2 text-text-darken-1">
                                            生成 {{dayjs(item.completed_at).format('YYYY/MM/DD HH:mm')}}
                                        </div>
                                        <div v-if="item.state === 'Completed' && item.expires_at !== null" class="text-body-2 text-text-darken-1">
                                            自動削除 {{dayjs(item.expires_at).format('YYYY/MM/DD HH:mm')}}
                                        </div>
                                        <div class="text-body-2">{{VideoClips.formatStatus(item)}}</div>
                                        <v-progress-linear v-if="VideoClips.isProcessing(item)" color="secondary"
                                            :model-value="VideoClips.progress(item)" />
                                    </div>
                                </div>
                                <div v-if="item.state === 'Completed'" class="d-flex flex-wrap justify-end ga-2 mt-2">
                                    <v-btn variant="text" color="secondary" @click="saveClip = item">
                                        <Icon icon="fluent:arrow-download-16-filled" width="18px" />
                                        <span class="ml-1">保存方法を選ぶ</span>
                                    </v-btn>
                                    <v-btn variant="text" color="error" @click="confirmIds = [item.id]">
                                        <Icon icon="fluent:delete-16-regular" width="18px" />
                                        <span class="ml-1">削除</span>
                                    </v-btn>
                                </div>
                            </article>
                        </v-sheet>
                    </div>
                    <v-progress-linear v-else-if="isLoading" indeterminate color="secondary" />
                </div>
            </div>
        </main>
        <VideoClipSaveDialog v-model="saveClip" />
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

import { onBeforeUnmount, onMounted, ref, watch } from 'vue';

import Breadcrumbs from '@/components/Breadcrumbs.vue';
import HeaderBar from '@/components/HeaderBar.vue';
import Navigation from '@/components/Navigation.vue';
import SPHeaderBar from '@/components/SPHeaderBar.vue';
import VideoClipSaveDialog from '@/components/Videos/Dialogs/VideoClipSaveDialog.vue';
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
const selectedIds = ref<string[]>([]);
const confirmIds = ref<string[]>([]);
const saveClip = ref<IVideoClip | null>(null);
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
        if (result.unavailable_ids.length > 0) Message.warning('削除できない動画があります。ダウンロード中の動画は完了後に再度お試しください。');
        confirmIds.value = [];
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
    selectedIds.value = [];
    confirmIds.value = [];
    saveClip.value = null;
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

    &__wrapper,
    &__details {
        min-width: 0;
    }

    &__header {
        @include smartphone-vertical {
            padding-inline: 8px;
        }
    }

    &__title {
        font-size: 24px;
        padding-block: 8px 20px;
        @include smartphone-vertical {
            font-size: 22px;
            padding-bottom: 16px;
        }
    }

    &__item + &__item {
        border-top: 1px solid rgb(var(--v-theme-background-lighten-2));
    }

}

</style>
