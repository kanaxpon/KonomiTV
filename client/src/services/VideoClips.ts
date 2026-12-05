import APIClient, { type IErrorResponse } from '@/services/APIClient';
import Utils from '@/utils';


export type VideoClipQuality = 'High' | 'Standard' | 'Low';
export type VideoClipState = 'Running' | 'Finalizing' | 'Completed' | 'Cancelling' | 'Cancelled' | 'Failed';

export interface IVideoClip {
    id: string;
    video_id: number;
    start_position_ms: number;
    end_position_ms: number;
    quality: VideoClipQuality;
    filename: string;
    state: VideoClipState;
    processed_ms: number;
    encoder: 'FFmpeg' | 'QSV' | null;
    expires_at: string | null;
    error_code: string | null;
    program_title: string;
    custom_filename: boolean | null;
    created_at: string | null;
    completed_at: string | null;
    duration_ms: number | null;
    file_size: number | null;
}

export interface IVideoClipFrame {
    reference: string;
    pts: string;
    position_ms: number;
    end_ms: number | null;
    image: string;
    first: boolean;
    last: boolean;
}

export interface IVideoClipCreateRequest {
    start_position_ms: number;
    end_position_ms: number;
    quality: VideoClipQuality;
    filename?: string;
    start_frame?: string;
    end_frame?: string;
}


class VideoClips {

    static isProcessing(clip: IVideoClip): boolean {
        return clip.state === 'Running' || clip.state === 'Finalizing' || clip.state === 'Cancelling';
    }

    static async listLibrary(signal: AbortSignal): Promise<{clips: IVideoClip[]; total_size: number}> {
        const response = await APIClient.get<{clips: IVideoClip[]; total_size: number}>('/videos/clips', {signal});
        if (response.type === 'error') {
            throw VideoClips.getError(response, '切り抜きの一覧を取得できませんでした。');
        }
        return response.data;
    }

    static async deleteCompleted(clipIds: string[]): Promise<{deleted_ids: string[]; unavailable_ids: string[]}> {
        const response = await APIClient.delete<{deleted_ids: string[]; unavailable_ids: string[]}>('/videos/clips', {
            data: {clip_ids: clipIds},
        });
        if (response.type === 'error') {
            throw VideoClips.getError(response, '切り抜きを削除できませんでした。');
        }
        return response.data;
    }

    static formatQuality(quality: VideoClipQuality): string {
        return {High: '高画質', Standard: '標準画質', Low: '低画質'}[quality];
    }

    static formatSize(bytes: number): string {
        return Utils.formatBytes(bytes).replace(/([A-Z]+)$/, ' $1');
    }

    static formatPosition(milliseconds: number): string {
        const hours = Math.floor(milliseconds / 3600000);
        const minutes = Math.floor(milliseconds / 60000) % 60;
        const seconds = Math.floor(milliseconds / 1000) % 60;
        const decimal = milliseconds % 1000;
        return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}.${String(decimal).padStart(3, '0')}`;
    }

    static formatStatus(clip: IVideoClip): string {
        switch (clip.state) {
            case 'Running': return `MP4に書き出し中… ${Math.floor(VideoClips.progress(clip))}%`;
            case 'Finalizing': return '書き出したMP4を確認中…';
            case 'Cancelling': return '書き出しをキャンセル中…';
            case 'Cancelled': return '書き出しをキャンセルしました。';
            case 'Completed': return '書き出し済み';
            case 'Failed': return VideoClips.getFailureMessage(clip);
        }
    }

    static progress(clip: IVideoClip): number {
        const duration = clip.end_position_ms - clip.start_position_ms;
        return Math.max(0, Math.min(100, clip.processed_ms / duration * 100));
    }

    static async list(videoId: number, signal: AbortSignal): Promise<IVideoClip[]> {
        const response = await APIClient.get<IVideoClip[]>(`/videos/${videoId}/clips`, {signal});
        if (response.type === 'error') {
            throw VideoClips.getError(response, '切り抜きの状態を取得できませんでした。');
        }
        return response.data;
    }

    static async getFrames(
        videoId: number, positionMs: number, direction: -1 | 0 | 1, anchorPTS: string | undefined, signal: AbortSignal,
    ): Promise<IVideoClipFrame[]> {
        const response = await APIClient.get<IVideoClipFrame[]>(`/videos/${videoId}/clips/frames`, {
            params: {position_ms: positionMs, direction, anchor_pts: anchorPTS}, signal,
        });
        if (response.type === 'error') {
            throw VideoClips.getError(response, 'この位置のフレームを取得できませんでした。');
        }
        return response.data;
    }

    static async create(videoId: number, request: IVideoClipCreateRequest): Promise<IVideoClip> {
        const response = await APIClient.post<IVideoClip>(`/videos/${videoId}/clips`, request);
        if (response.type === 'error') {
            if (response.status === 409) throw new Error('フレームの選択が失効しました。開始と終了を指定し直してください。');
            throw VideoClips.getError(response, '書き出しを開始できませんでした。');
        }
        return response.data;
    }

    static async cancel(clip: IVideoClip): Promise<IVideoClip> {
        const response = await APIClient.delete<IVideoClip>(`/videos/${clip.video_id}/clips/${clip.id}`);
        if (response.type === 'error') {
            throw VideoClips.getError(response, '書き出しをキャンセルできませんでした。');
        }
        return response.data;
    }

    static async authorizeDownload(clip: IVideoClip, signal?: AbortSignal): Promise<string> {
        const path = `/videos/${clip.video_id}/clips/${clip.id}/download`;
        const response = await APIClient.post<void>(path, undefined, {signal});
        if (response.type === 'error') {
            throw VideoClips.getError(response, 'MP4をダウンロードできませんでした。');
        }
        // Cookie 発行後、ブラウザーの添付ダウンロードへ引き継ぐ
        return Utils.api_base_url + path;
    }

    static async getThumbnail(clip: IVideoClip, signal: AbortSignal): Promise<Blob | null> {
        const response = await APIClient.get<Blob>(`/videos/${clip.video_id}/clips/${clip.id}/thumbnail`, {
            responseType: 'blob', signal,
        });
        return response.type === 'success' ? response.data : null;
    }

    static async authorizePlayback(clip: IVideoClip, signal: AbortSignal): Promise<string> {
        const path = `/videos/${clip.video_id}/clips/${clip.id}/playback`;
        const response = await APIClient.post<void>(path, undefined, {signal});
        if (response.type === 'error') throw VideoClips.getError(response, 'MP4を再生できませんでした。');
        return Utils.api_base_url + path;
    }

    static getFailureMessage(clip: IVideoClip): string {
        if (clip.error_code === 'InsufficientStorage') {
            return 'サーバーの空き容量が不足しています。';
        }
        if (clip.error_code === 'TimedOut') {
            return '書き出しが時間内に完了しませんでした。';
        }
        return 'MP4に書き出せませんでした。範囲を調整してお試しください。';
    }

    private static getError(response: IErrorResponse, fallback: string): Error {
        switch (response.status) {
            case 401: return new Error('切り抜きを使うにはログインしてください。');
            case 404: return new Error('録画または切り抜きが見つかりません。');
            case 422: return new Error('録画の状態と切り抜き範囲を確認してください。');
            case 429: return new Error('サーバーで別の動画をMP4に書き出し中です。完了してからお試しください。');
            case 507: return new Error('サーバーの空き容量が不足しています。');
            default: return new Error(fallback);
        }
    }
}

export default VideoClips;
