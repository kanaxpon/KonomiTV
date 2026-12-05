<template>
    <article class="video-clip-card" :class="{'video-clip-card--selected': selected, 'video-clip-card--interactive': completed}"
        @click="activateCard">
        <div class="video-clip-card__thumbnail">
            <div v-if="completed" v-intersect.once="loadThumbnail" class="video-clip-card__image">
                <img v-if="thumbnailURL" :src="thumbnailURL" alt="" loading="lazy" decoding="async"
                    @error="clearThumbnail">
                <Icon v-else icon="fluent:filmstrip-20-regular" width="24px" />
            </div>
            <div v-else class="video-clip-card__image">
                <Icon icon="fluent:filmstrip-20-regular" width="24px" />
            </div>
            <span v-if="completed" class="video-clip-card__duration">
                {{durationLabel}}
            </span>
        </div>
        <div class="video-clip-card__details">
            <h3 class="video-clip-card__title text-body-2 font-weight-bold" :title="clip.program_title"
                v-html="ProgramUtils.decorateProgramInfo({title: clip.program_title || '録画番組'}, 'title')"></h3>
            <div class="video-clip-card__metadata">
                <div class="text-caption text-text-darken-1">
                    {{clock(clip.start_position_ms)}} – {{clock(clip.end_position_ms)}}
                </div>
                <div class="text-caption text-text-darken-1">
                    {{VideoClips.formatQuality(clip.quality)}}
                    <template v-if="clip.file_size !== null"> · {{VideoClips.formatSize(clip.file_size)}}</template>
                </div>
                <div v-if="completed && clip.expires_at" class="text-caption text-text-darken-1">
                    保存期限：<span class="text-no-wrap">{{dayjs(clip.expires_at).format('M/D HH:mm')}}</span>
                </div>
                <div v-if="clip.state !== 'Completed'" class="text-caption mt-1">{{VideoClips.formatStatus(clip)}}</div>
                <v-progress-linear v-if="VideoClips.isProcessing(clip)" color="secondary"
                    :model-value="VideoClips.progress(clip)" />
            </div>
        </div>
        <div class="video-clip-card__actions" @click.stop>
            <template v-if="selectionMode">
                <v-checkbox-btn v-if="completed" :model-value="selected" color="secondary" class="video-clip-card__select"
                    :aria-label="`${clip.program_title} の切り抜きを選択`"
                    @update:model-value="emit('update:selected', $event === true)" />
            </template>
            <template v-else>
                <v-btn v-if="completed" variant="text" color="text-darken-1" icon size="44"
                    aria-label="動画を保存" v-ftooltip.bottom="'動画を保存'" @click="emit('save')">
                    <Icon icon="fluent:arrow-download-16-regular" width="19px" />
                </v-btn>
                <v-menu location="bottom end">
                    <template #activator="{props}">
                        <v-btn v-bind="props" variant="text" color="text" icon size="44" aria-label="切り抜きの操作">
                            <Icon icon="fluent:more-vertical-20-regular" width="20px" />
                        </v-btn>
                    </template>
                    <v-list density="compact" bg-color="background-lighten-1">
                        <v-list-item v-if="completed" @click="$emit('save')">
                            <template #prepend><Icon icon="fluent:arrow-download-16-regular" width="20px" /></template>
                            <v-list-item-title class="ml-3">動画を保存</v-list-item-title>
                        </v-list-item>
                        <v-list-item v-if="completed" @click="$emit('play')">
                            <template #prepend><Icon icon="fluent:play-20-regular" width="20px" /></template>
                            <v-list-item-title class="ml-3">切り抜き動画を再生</v-list-item-title>
                        </v-list-item>
                        <v-list-item @click="$emit('details')">
                            <template #prepend><Icon icon="fluent:info-20-regular" width="20px" /></template>
                            <v-list-item-title class="ml-3">ファイル情報を表示</v-list-item-title>
                        </v-list-item>
                        <template v-if="completed">
                            <v-divider />
                            <v-list-item class="text-error" @click="$emit('remove')">
                                <template #prepend><Icon icon="fluent:delete-16-regular" width="20px" /></template>
                                <v-list-item-title class="ml-3">削除</v-list-item-title>
                            </v-list-item>
                        </template>
                    </v-list>
                </v-menu>
            </template>
        </div>
    </article>
</template>

<script setup lang="ts">

import { computed, onBeforeUnmount, ref } from 'vue';

import VideoClips, { type IVideoClip } from '@/services/VideoClips';
import { dayjs } from '@/utils';
import { ProgramUtils } from '@/utils/ProgramUtils';

const props = defineProps<{clip: IVideoClip; selectionMode: boolean; selected: boolean}>();
const emit = defineEmits<{'update:selected': [selected: boolean]; save: []; play: []; details: []; remove: []}>();

const completed = computed(() => props.clip.state === 'Completed');
const durationLabel = computed(() => {
    const duration = props.clip.duration_ms ?? props.clip.end_position_ms - props.clip.start_position_ms;
    const formatted = clock(duration);
    return formatted.startsWith('0:') ? formatted.slice(2) : formatted;
});

function clock(ms: number): string {
    return VideoClips.formatPosition(ms).slice(0, -4);
}

function activateCard() {
    if (!completed.value) return;
    if (props.selectionMode) emit('update:selected', !props.selected);
    else emit('play');
}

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
    grid-template-columns: auto minmax(0, 1fr) 44px;
    padding: 8px 12px;
    gap: 10px;
    align-items: center;

    @include smartphone-vertical {
        gap: 8px;
        padding-inline: 8px 4px;
    }

    &--interactive {
        cursor: pointer;
    }

    &--selected {
        background-color: rgb(var(--v-theme-background-lighten-2));
    }

    &__actions {
        display: flex;
        flex-direction: column;
        justify-content: center;
        min-height: 88px;
    }

    &__select {
        --v-selection-control-size: 44px;
        width: 44px;
    }

    &__thumbnail {
        position: relative;
        width: 160px;
        aspect-ratio: 16 / 9;
        border-radius: 4px;
        overflow: hidden;
        background: rgb(var(--v-theme-background));

        @include smartphone-vertical {
            width: clamp(88px, 28vw, 120px);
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

    &__title {
        display: -webkit-box;
        -webkit-box-orient: vertical;
        -webkit-line-clamp: 2;
        overflow: hidden;
    }
}

</style>
