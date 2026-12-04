<template>
    <article class="video-clip-card pa-3">
        <div class="video-clip-card__thumbnail">
            <div v-if="clip.state === 'Completed'" v-intersect.once="loadThumbnail" class="video-clip-card__image">
                <img v-if="thumbnailURL" :src="thumbnailURL" alt="" loading="lazy" decoding="async"
                    @error="clearThumbnail">
                <Icon v-else icon="fluent:filmstrip-20-regular" width="24px" />
            </div>
            <div v-else class="video-clip-card__image">
                <Icon icon="fluent:filmstrip-20-regular" width="24px" />
            </div>
            <span v-if="clip.state === 'Completed'" class="video-clip-card__duration">
                {{VideoClips.formatPosition(clip.duration_ms ?? clip.end_position_ms - clip.start_position_ms)}}
            </span>
        </div>
        <div class="video-clip-card__details">
            <div class="d-flex align-start">
                <h3 class="text-body-2 font-weight-bold flex-grow-1"
                    v-html="ProgramUtils.decorateProgramInfo({title: clip.program_title || '録画番組'}, 'title')"></h3>
                <v-menu location="bottom end">
                    <template #activator="{props}">
                        <v-btn v-bind="props" class="video-clip-card__menu" variant="text" color="text" icon size="44" aria-label="切り抜きの操作">
                            <Icon icon="fluent:more-vertical-20-regular" width="20px" />
                        </v-btn>
                    </template>
                    <v-list density="compact" bg-color="background-lighten-1">
                        <v-list-item v-if="clip.state === 'Completed'" @click="$emit('save')">
                            <template #prepend><Icon icon="fluent:arrow-download-16-regular" width="20px" /></template>
                            <v-list-item-title class="ml-3">保存方法を選ぶ</v-list-item-title>
                        </v-list-item>
                        <v-list-item v-if="clip.state === 'Completed'" @click="$emit('play')">
                            <template #prepend><Icon icon="fluent:play-20-regular" width="20px" /></template>
                            <v-list-item-title class="ml-3">切り抜き動画を再生</v-list-item-title>
                        </v-list-item>
                        <v-list-item @click="$emit('details')">
                            <template #prepend><Icon icon="fluent:info-20-regular" width="20px" /></template>
                            <v-list-item-title class="ml-3">ファイル情報を表示</v-list-item-title>
                        </v-list-item>
                        <template v-if="clip.state === 'Completed'">
                            <v-divider />
                            <v-list-item class="text-error" @click="$emit('remove')">
                                <template #prepend><Icon icon="fluent:delete-16-regular" width="20px" /></template>
                                <v-list-item-title class="ml-3">削除</v-list-item-title>
                            </v-list-item>
                        </template>
                    </v-list>
                </v-menu>
            </div>
            <div class="text-caption text-text-darken-1">
                {{VideoClips.formatPosition(clip.start_position_ms)}} – {{VideoClips.formatPosition(clip.end_position_ms)}}
            </div>
            <div class="text-caption text-text-darken-1">
                MP4 · {{VideoClips.formatQuality(clip.quality)}}
                <template v-if="clip.file_size !== null"> · {{Utils.formatBytes(clip.file_size)}}</template>
                <template v-if="clip.custom_filename"> · ファイル名指定</template>
            </div>
            <div class="d-flex flex-wrap ga-0 ga-sm-3 text-caption text-text-darken-1">
                <div v-if="clip.completed_at || clip.created_at">
                    生成 {{dayjs(clip.completed_at ?? clip.created_at).format('YYYY/MM/DD HH:mm')}}
                </div>
            </div>
            <div v-if="clip.state === 'Completed' && clip.expires_at" class="text-caption text-text-darken-1">
                自動削除 {{dayjs(clip.expires_at).format('YYYY/MM/DD HH:mm')}}
            </div>
            <div v-if="clip.state !== 'Completed'" class="text-caption mt-1">{{VideoClips.formatStatus(clip)}}</div>
            <v-progress-linear v-if="VideoClips.isProcessing(clip)" color="secondary"
                :model-value="VideoClips.progress(clip)" />
            <div v-if="clip.state === 'Completed'" class="d-flex align-center justify-end">
                <v-checkbox-btn :model-value="selected" color="secondary" class="flex-grow-0 mr-auto"
                    :aria-label="`${clip.program_title} の切り抜きを選択`"
                    @update:model-value="$emit('update:selected', $event === true)" />
                <v-btn variant="text" color="secondary" size="small" height="44" class="px-2" @click="$emit('save')">
                    <Icon icon="fluent:arrow-download-16-filled" width="16px" />
                    <span class="ml-1">保存方法を選ぶ</span>
                </v-btn>
            </div>
        </div>
    </article>
</template>

<script setup lang="ts">

import { onBeforeUnmount, ref } from 'vue';

import VideoClips, { type IVideoClip } from '@/services/VideoClips';
import Utils, { dayjs } from '@/utils';
import { ProgramUtils } from '@/utils/ProgramUtils';

const props = defineProps<{clip: IVideoClip; selected: boolean}>();
defineEmits<{'update:selected': [selected: boolean]; save: []; play: []; details: []; remove: []}>();

const thumbnailURL = ref<string | null>(null);
const request = new AbortController();

async function loadThumbnail(visible: boolean) {
    if (!visible) return;
    const blob = await VideoClips.getThumbnail(props.clip, request.signal);
    if (blob !== null && !request.signal.aborted) thumbnailURL.value = URL.createObjectURL(blob);
}

function clearThumbnail() {
    if (thumbnailURL.value !== null) URL.revokeObjectURL(thumbnailURL.value);
    thumbnailURL.value = null;
}

onBeforeUnmount(() => {
    request.abort();
    clearThumbnail();
});

</script>

<style lang="scss" scoped>

.video-clip-card {
    display: grid;
    grid-template-columns: 180px minmax(0, 1fr);
    gap: 12px;
    align-items: start;

    @include smartphone-vertical {
        grid-template-columns: clamp(84px, 28vw, 120px) minmax(0, 1fr);
        gap: 8px;
    }

    &__thumbnail {
        position: relative;
        aspect-ratio: 16 / 9;
        border-radius: 4px;
        overflow: hidden;
        background: rgb(var(--v-theme-background));
    }

    &__image {
        width: 100%;
        height: 100%;
        display: grid;
        place-items: center;
        color: rgb(var(--v-theme-text-darken-1));

        img {
            width: 100%;
            height: 100%;
            object-fit: cover;
        }
    }

    &__duration {
        position: absolute;
        bottom: 4px;
        right: 4px;
        padding: 3px 4px;
        border-radius: 2px;
        background: rgb(0 0 0 / 70%);
        color: white;
        font-size: 11px;
        line-height: 1;
    }

    @media (min-width: 600px) {
        &__menu {
            position: absolute;
            top: -6px;
            right: 0;
        }

        h3 {
            padding-right: 44px;
        }
    }

    &__details {
        position: relative;
        min-width: 0;
        overflow-wrap: anywhere;

        h3 {
            min-width: 0;
        }
    }
}

</style>
