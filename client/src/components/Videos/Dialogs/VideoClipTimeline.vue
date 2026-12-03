<template>
    <div class="clip-timeline">
        <div class="d-flex align-center ga-1 mb-1">
            <v-btn icon size="small" variant="text" color="text" aria-label="前の時間帯"
                :disabled="viewStart === 0" @click="pan(-1)">
                <Icon icon="fluent:chevron-left-16-regular" width="16px" />
            </v-btn>
            <span class="text-caption text-text-darken-1 mr-auto">{{formatPosition(viewStart)}} – {{formatPosition(viewEnd)}}</span>
            <v-btn icon size="small" variant="text" color="text" aria-label="次の時間帯"
                :disabled="viewEnd >= durationMs" @click="pan(1)">
                <Icon icon="fluent:chevron-right-16-regular" width="16px" />
            </v-btn>
            <v-btn icon size="small" variant="text" color="text" aria-label="縮小"
                :disabled="zoomIndex === 0" @click="zoom(-1)">
                <Icon icon="fluent:zoom-out-16-regular" width="16px" />
            </v-btn>
            <v-btn icon size="small" variant="text" color="text" aria-label="拡大"
                :disabled="zoomIndex === zoomLevels.length - 1 || viewDuration <= minimumViewMs" @click="zoom(1)">
                <Icon icon="fluent:zoom-in-16-regular" width="16px" />
            </v-btn>
        </div>

        <div ref="rail" class="clip-timeline__rail" aria-label="切り抜きタイムライン"
            @pointermove="move" @pointerup="finish" @pointercancel="cancel" @lostpointercapture="cancel">
            <div class="clip-timeline__track" @pointerdown="begin($event, 'playhead', true)">
                <div class="clip-timeline__tiles" aria-hidden="true">
                    <span v-for="(style, index) in tileStyles" :key="index" :style="style"></span>
                </div>
                <span v-if="!spriteReady" class="clip-timeline__placeholder" aria-hidden="true">
                    <Icon icon="fluent:image-16-regular" width="16px" />
                </span>
                <div class="clip-timeline__shade" :style="{width: percent(selection[0])}" aria-hidden="true"></div>
                <div class="clip-timeline__shade clip-timeline__shade--after"
                    :style="{left: percent(selection[1])}" aria-hidden="true"></div>
                <div v-if="rangeVisible" class="clip-timeline__selection"
                    :style="{left: percent(selection[0]), right: `${100 - ratio(selection[1]) * 100}%`}" aria-hidden="true"></div>
            </div>
            <div v-if="isInView(playhead)" class="clip-timeline__play-line" :style="{left: percent(playhead)}" aria-hidden="true"></div>
            <div v-for="control in visibleControls" :key="control.name" class="clip-timeline__control"
                :class="`clip-timeline__control--${control.name}`" :style="{left: percent(control.value)}"
                role="slider" tabindex="0" :aria-label="control.label" :aria-valuemin="control.min" :aria-valuemax="control.max"
                :aria-valuenow="control.value" :aria-valuetext="formatPosition(control.value)"
                @pointerdown.stop="begin($event, control.name)" @keydown="adjust($event, control.name)"
                @keyup="finishKeyboard" @blur="commitKeyboard">
                <span v-if="control.name !== 'playhead'" :class="`clip-timeline__grip clip-timeline__grip--${control.name}`">
                    <Icon :icon="control.name === 'start' ? 'fluent:chevron-left-16-regular' : 'fluent:chevron-right-16-regular'"
                        width="14px" />
                </span>
                <span v-else class="clip-timeline__play-grip"></span>
            </div>
        </div>
    </div>
</template>
<script setup lang="ts">

import { computed, ref, watch, type CSSProperties } from 'vue';

import { type IThumbnailTileInfo } from '@/services/Videos';

type Control = 'start' | 'end' | 'playhead';

const props = defineProps<{
    durationMs: number;
    spriteUrl: string;
    tile: IThumbnailTileInfo | null;
    formatPosition: (ms: number) => string;
}>();
const selection = defineModel<[number, number]>('selection', {required: true});
const playhead = defineModel<number>('playhead', {required: true});
const emit = defineEmits<{seek: [ms: number]; interact: []}>();

const tileCount = 6;
const minimumViewMs = 2000;
const zoomLevels = [1, 4, 16, 64, 256];
const zoomIndex = ref(0);
const viewStart = ref(0);
const viewDuration = computed(() => Math.min(props.durationMs, Math.max(minimumViewMs,
    Math.round(props.durationMs / zoomLevels[zoomIndex.value]))));
const viewEnd = computed(() => viewStart.value + viewDuration.value);
const spriteReady = ref(false);
const rail = ref<HTMLElement | null>(null);
let drag: {
    pointerId: number;
    control: Control;
    originX: number;
    initialValue: number;
    width: number;
    originalRange: [number, number];
    originalPlayhead: number;
} | null = null;
let keyboardPending = false;

// シークプレビューと同じ既存の画像を一枚だけ読み込み、応答が代替画像の場合は寸法の検証で検出する
watch(() => [props.spriteUrl, props.tile] as const, ([url, tile], _, onCleanup) => {
    spriteReady.value = false;
    if (tile === null || tile.interval_sec <= 0 || tile.total_tiles < 1
        || tile.column_count < 1 || tile.row_count < 1) return;
    const sprite = new Image();
    sprite.onload = () => {
        spriteReady.value = sprite.naturalWidth === tile.image_width && sprite.naturalHeight === tile.image_height;
    };
    sprite.src = url;
    onCleanup(() => { sprite.onload = null; });
}, {immediate: true});

const tileStyles = computed<CSSProperties[]>(() => {
    const tile = props.tile;
    return Array.from({length: tileCount}, (_, index) => {
        if (!spriteReady.value || tile === null) return {};
        const ms = viewStart.value + viewDuration.value * (index + 0.5) / tileCount;
        const sample = Math.min(tile.total_tiles - 1, Math.floor(ms / 1000 / tile.interval_sec));
        const column = sample % tile.column_count;
        const row = Math.floor(sample / tile.column_count);
        return {
            backgroundImage: `url("${props.spriteUrl}")`,
            backgroundSize: `${tile.column_count * 100}% ${tile.row_count * 100}%`,
            backgroundPosition: `${tile.column_count > 1 ? 100 * column / (tile.column_count - 1) : 0}%
                ${tile.row_count > 1 ? 100 * row / (tile.row_count - 1) : 0}%`,
        };
    });
});

function isInView(ms: number): boolean {
    return ms >= viewStart.value && ms <= viewEnd.value;
}

function ratio(ms: number): number {
    return Math.max(0, Math.min(1, (ms - viewStart.value) / viewDuration.value));
}

function percent(ms: number): string {
    return `${ratio(ms) * 100}%`;
}

const rangeVisible = computed(() => selection.value[0] < viewEnd.value && selection.value[1] > viewStart.value);
const controls = computed<{name: Control; label: string; value: number; min: number; max: number}[]>(() => [
    {name: 'start', label: '開始ハンドル', value: selection.value[0], min: 0, max: Math.max(0, selection.value[1] - 1)},
    {name: 'end', label: '終了ハンドル', value: selection.value[1], min: Math.min(props.durationMs, selection.value[0] + 1),
        max: props.durationMs},
    {name: 'playhead', label: '再生位置', value: playhead.value, min: 0, max: props.durationMs},
]);
const visibleControls = computed(() => controls.value.filter((control) => isInView(control.value)));

function setViewStart(ms: number) {
    viewStart.value = Math.max(0, Math.min(props.durationMs - viewDuration.value, Math.round(ms)));
}

function center(ms: number) {
    if (!isInView(ms)) setViewStart(ms - viewDuration.value / 2);
}
defineExpose({center});

function zoom(direction: number) {
    const focus = isInView(playhead.value) ? playhead.value : viewStart.value + viewDuration.value / 2;
    zoomIndex.value = Math.max(0, Math.min(zoomLevels.length - 1, zoomIndex.value + direction));
    setViewStart(focus - viewDuration.value / 2);
}

function pan(direction: number) {
    setViewStart(viewStart.value + direction * viewDuration.value / 2);
}

function setPosition(name: Control, ms: number) {
    const control = controls.value.find((item) => item.name === name)!;
    const next = Math.max(control.min, Math.min(control.max, Math.round(ms)));
    if (name === 'start') {
        selection.value = [next, selection.value[1]];
    } else if (name === 'end') {
        selection.value = [selection.value[0], next];
    }
    playhead.value = next;
}

function begin(event: PointerEvent, control: Control, jump = false) {
    if (event.button !== 0 || drag !== null || rail.value === null) return;
    const bounds = rail.value.getBoundingClientRect();
    const target = controls.value.find((item) => item.name === control)!;
    const initialValue = jump ? viewStart.value + (event.clientX - bounds.left) / bounds.width * viewDuration.value : target.value;
    drag = {
        pointerId: event.pointerId,
        control,
        originX: event.clientX,
        initialValue,
        width: bounds.width,
        originalRange: [...selection.value],
        originalPlayhead: playhead.value,
    };
    emit('interact');
    rail.value.setPointerCapture(event.pointerId);
    if (jump) setPosition(control, initialValue);
}

function move(event: PointerEvent) {
    if (drag?.pointerId !== event.pointerId) return;
    const ms = drag.initialValue + (event.clientX - drag.originX) / drag.width * viewDuration.value;
    setPosition(drag.control, Math.max(viewStart.value, Math.min(viewEnd.value, ms)));
}

function finish(event: PointerEvent) {
    if (drag?.pointerId !== event.pointerId) return;
    move(event);
    drag = null;
    emit('seek', playhead.value);
}

function cancel(event: PointerEvent) {
    if (drag?.pointerId !== event.pointerId) return;
    selection.value = drag.originalRange;
    playhead.value = drag.originalPlayhead;
    drag = null;
}

function adjust(event: KeyboardEvent, name: Control) {
    const direction = event.key === 'ArrowRight' || event.key === 'ArrowUp' ? 1 :
        event.key === 'ArrowLeft' || event.key === 'ArrowDown' ? -1 : 0;
    const control = controls.value.find((item) => item.name === name)!;
    if (direction === 0 && event.key !== 'Home' && event.key !== 'End') return;
    event.preventDefault();
    event.stopPropagation();
    const step = event.altKey ? 1 : event.shiftKey ? 1000 : 100;
    let next = control.value + direction * step;
    if (event.key === 'Home') next = control.min;
    if (event.key === 'End') next = control.max;
    if (!keyboardPending) emit('interact');
    keyboardPending = true;
    setPosition(name, next);
    center(playhead.value);
}

function finishKeyboard(event: KeyboardEvent) {
    if (['ArrowRight', 'ArrowUp', 'ArrowLeft', 'ArrowDown', 'Home', 'End'].includes(event.key)) {
        commitKeyboard();
    }
}

function commitKeyboard() {
    if (!keyboardPending) return;
    keyboardPending = false;
    emit('seek', playhead.value);
}

</script>
<style lang="scss" scoped>

.clip-timeline__rail {
    position: relative;
    // タイルと操作座標の基準を揃え、両端でもハンドルのタッチ領域を確保する
    margin: 0 20px;
    padding-bottom: 30px;
    user-select: none;
}

.clip-timeline__track {
    position: relative;
    min-height: 38px;
    overflow: hidden;
    border-radius: 5px;
    background: rgb(var(--v-theme-surface));
    touch-action: none;
}

.clip-timeline__tiles {
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    height: 100%;
    min-height: inherit;
    span {
        aspect-ratio: 16 / 9;
        background-repeat: no-repeat;
        border-right: 1px solid rgb(var(--v-theme-background), 0.45);
    }
}

.clip-timeline__placeholder {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    color: rgb(var(--v-theme-text-darken-1));
    pointer-events: none;
}

.clip-timeline__shade,
.clip-timeline__selection {
    position: absolute;
    inset-block: 0;
    pointer-events: none;
}

.clip-timeline__shade {
    left: 0;
    background: rgba(0, 0, 0, 0.58);
    &--after {
        right: 0;
    }
}

.clip-timeline__selection {
    border: 2px solid rgb(var(--v-theme-secondary));
    border-radius: 4px;
}

.clip-timeline__play-line {
    position: absolute;
    z-index: 2;
    top: -3px;
    bottom: 15px;
    width: 2px;
    background: rgb(var(--v-theme-text));
    box-shadow: 0 0 3px #000;
    pointer-events: none;
    transform: translateX(-50%);
}

.clip-timeline__control {
    position: absolute;
    z-index: 3;
    width: 44px;
    touch-action: none;
    cursor: ew-resize;
    outline-offset: -2px;
    &:focus-visible {
        outline: 2px solid rgb(var(--v-theme-text));
        border-radius: 5px;
    }
    &--start,
    &--end {
        top: -3px;
        bottom: 27px;
        min-height: 44px;
    }
    &--start {
        transform: translateX(-100%);
    }
    &--playhead {
        bottom: -4px;
        height: 34px;
        transform: translateX(-50%);
        z-index: 4;
    }
}

.clip-timeline__grip {
    position: absolute;
    inset-block: 3px;
    display: grid;
    place-items: center;
    width: 17px;
    color: #fff;
    background: rgb(var(--v-theme-secondary));
    &--start {
        right: 0;
        border-radius: 5px 0 0 5px;
    }
    &--end {
        left: 0;
        border-radius: 0 5px 5px 0;
    }
}

.clip-timeline__play-grip {
    position: absolute;
    top: 5px;
    left: 50%;
    width: 14px;
    height: 14px;
    border-radius: 4px;
    background: rgb(var(--v-theme-text));
    box-shadow: 0 1px 4px #000;
    transform: translateX(-50%);
}

</style>
