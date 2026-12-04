<template>
    <article class="video-clip-card">
        <div class="align-center video-clip-card__media">
            <v-checkbox-btn v-if="clip.state === 'Completed'" :model-value="selected" color="secondary"
                class="video-clip-card__select flex-grow-0 flex-shrink-0" :aria-label="`${clip.program_title} の切り抜きを選択`"
                @update:model-value="$emit('update:selected', $event === true)" />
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
        </div>
        <div class="video-clip-card__details">
            <h3 class="text-body-2 font-weight-bold"
                v-html="ProgramUtils.decorateProgramInfo({title: clip.program_title || '録画番組'}, 'title')"></h3>
            <div class="video-clip-card__metadata">
                <div class="text-caption text-text-darken-1">
                    {{VideoClips.formatPosition(clip.start_position_ms)}} – {{VideoClips.formatPosition(clip.end_position_ms)}}
                </div>
                <div class="text-caption text-text-darken-1">
                    MP4 · {{VideoClips.formatQuality(clip.quality)}}
                    <template v-if="clip.file_size !== null"> · {{Utils.formatBytes(clip.file_size)}}</template>
                    <template v-if="clip.custom_filename"> · ファイル名指定</template>
                </div>
                <div class="d-flex flex-wrap ga-sm-3 text-caption text-text-darken-1">
                    <span v-if="clip.completed_at || clip.created_at">
                        生成 {{dayjs(clip.completed_at ?? clip.created_at).format('YYYY/MM/DD HH:mm')}}
                    </span>
                    <span v-if="clip.state === 'Completed' && clip.expires_at">
                        自動削除 {{dayjs(clip.expires_at).format('YYYY/MM/DD HH:mm')}}
                    </span>
                </div>
                <div v-if="clip.state !== 'Completed'" class="text-caption mt-1">{{VideoClips.formatStatus(clip)}}</div>
                <v-progress-linear v-if="VideoClips.isProcessing(clip)" color="secondary"
                    :model-value="VideoClips.progress(clip)" />
            </div>
        </div>
        <div class="d-flex video-clip-card__actions">
            <v-btn v-if="clip.state === 'Completed'" variant="text" color="secondary" height="44"
                class="video-clip-card__save" aria-label="保存方法を選ぶ" v-ftooltip.bottom="'保存方法を選ぶ'"
                @click="$emit('save')">
                <Icon icon="fluent:arrow-download-16-filled" width="18px" />
                <span class="ml-1 video-clip-card__save-label">保存方法を選ぶ</span>
            </v-btn>
            <v-menu location="bottom end">
                <template #activator="{props}">
                    <v-btn v-bind="props" variant="text" color="text" icon size="44" aria-label="切り抜きの操作">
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
    grid-template-columns: auto minmax(0, 1fr) auto;
    padding: 8px 12px;
    gap: 12px;
    align-items: start;

    @include smartphone-vertical {
        gap: 6px;
        padding-inline: 6px;
    }

    &__media {
        display: grid;
        grid-template-columns: 44px auto;
    }

    &__select {
        grid-area: 1 / 1;
        --v-selection-control-size: 44px;
        width: 44px;
    }

    &__thumbnail {
        position: relative;
        grid-area: 1 / 2;
        width: 180px;
        aspect-ratio: 16 / 9;
        border-radius: 4px;
        overflow: hidden;
        background: rgb(var(--v-theme-background));

        @include smartphone-vertical {
            width: clamp(72px, 24vw, 110px);
        }

        @media (min-width: 601px) and (max-width: 960px) {
            width: 128px;
        }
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

    &__details {
        min-width: 0;
        overflow-wrap: anywhere;
    }

    @media (max-width: 960px) {
        &__actions {
            flex-direction: column;
        }

        &__save {
            min-width: 44px;
            width: 44px;
            padding: 0;
        }

        &__save-label {
            display: none;
        }
    }

    @media (max-width: 359px) {
        &__details {
            display: contents;
        }

        h3 {
            grid-area: 1 / 2;
            overflow-wrap: anywhere;
        }

        &__media {
            grid-area: 1 / 1;
        }

        &__actions {
            grid-area: 1 / 3;
        }

        &__metadata {
            grid-area: 2 / 2 / 3 / 4;
            overflow-wrap: anywhere;
        }
    }
}

</style>
