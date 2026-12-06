// The long-GOP helper's decoder: one file's picture, any frame of it on asking, counted in
// presentation order. Opening reads every packet of the picture once, for each frame's
// timestamp and which are keyframes; a frame is then found by decoding from the keyframe
// before it, and the decoder kept where it got to, so the next frame on is one more
// decode. Frames come out converted to the pixel format asked for (as ingest's copy is
// made in), planes packed tight one after another, as the engine's decoder hands them.

#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/imgutils.h>
#include <libavutil/pixdesc.h>
#include <libswscale/swscale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct LgFile {
    AVFormatContext *fmt;
    AVCodecContext *dec;
    AVPacket *pkt;
    AVFrame *frame;
    struct SwsContext *sws;
    int stream;
    int64_t *pts;       // each frame's timestamp, in presentation order
    int64_t frames;
    int64_t *keys;      // the keyframes' frame numbers, ascending
    int64_t nkeys;
    int64_t at;         // the frame last given out by the decoder, -1 if none since a seek
    int ended;          // the demuxer is at the end, and the decoder drained
    enum AVPixelFormat want;
} LgFile;

typedef struct LgInfo {
    int64_t frames;
    int rate_num, rate_den;
    int width, height;
    const char *pix_fmt;
    int64_t gop;
} LgInfo;

static void set_err(char *err, int errlen, const char *what, int code) {
    char msg[128] = "";
    if (code < 0) av_strerror(code, msg, sizeof msg);
    snprintf(err, errlen, "%s%s%s", what, code < 0 ? ": " : "", msg);
}

static int cmp64(const void *a, const void *b) {
    int64_t x = *(const int64_t *)a, y = *(const int64_t *)b;
    return x < y ? -1 : x > y;
}

// The frame number of timestamp `t`, or -1.
static int64_t frame_of(const LgFile *f, int64_t t) {
    int64_t lo = 0, hi = f->frames - 1;
    while (lo <= hi) {
        int64_t mid = (lo + hi) / 2;
        if (f->pts[mid] == t) return mid;
        if (f->pts[mid] < t) lo = mid + 1; else hi = mid - 1;
    }
    return -1;
}

void lg_close(LgFile *f) {
    if (!f) return;
    sws_freeContext(f->sws);
    av_frame_free(&f->frame);
    av_packet_free(&f->pkt);
    avcodec_free_context(&f->dec);
    avformat_close_input(&f->fmt);
    free(f->pts);
    free(f->keys);
    free(f);
}

LgFile *lg_open(const char *path, const char *want, LgInfo *info, char *err, int errlen) {
    /* FFmpeg's own warnings (a full-range file's yuvj format "deprecated", say) would fill
       the engine's log on every file: what fails comes back in err. */
    av_log_set_level(AV_LOG_ERROR);
    LgFile *f = calloc(1, sizeof *f);
    int r;
    if (!f) { set_err(err, errlen, "out of memory", 0); return NULL; }
    f->at = -1;
    if ((r = avformat_open_input(&f->fmt, path, NULL, NULL)) < 0) { set_err(err, errlen, "opening it", r); goto fail; }
    if ((r = avformat_find_stream_info(f->fmt, NULL)) < 0) { set_err(err, errlen, "reading its streams", r); goto fail; }
    const AVCodec *codec = NULL;
    if ((f->stream = av_find_best_stream(f->fmt, AVMEDIA_TYPE_VIDEO, -1, -1, &codec, 0)) < 0) { set_err(err, errlen, "it has no picture", f->stream); goto fail; }
    AVStream *st = f->fmt->streams[f->stream];
    for (unsigned i = 0; i < f->fmt->nb_streams; i++)
        if ((int)i != f->stream) f->fmt->streams[i]->discard = AVDISCARD_ALL;

    // Every packet's timestamp, and the keyframes'.
    int64_t cap = 4096, kcap = 256, n = 0, nk = 0;
    int64_t *keypts = malloc(kcap * sizeof *keypts);
    f->pts = malloc(cap * sizeof *f->pts);
    f->pkt = av_packet_alloc();
    if (!f->pts || !keypts || !f->pkt) { free(keypts); set_err(err, errlen, "out of memory", 0); goto fail; }
    while ((r = av_read_frame(f->fmt, f->pkt)) >= 0) {
        if (f->pkt->stream_index == f->stream) {
            int64_t t = f->pkt->pts != AV_NOPTS_VALUE ? f->pkt->pts : f->pkt->dts;
            if (t == AV_NOPTS_VALUE) { av_packet_unref(f->pkt); free(keypts); set_err(err, errlen, "a frame has no timestamp", 0); goto fail; }
            if (n == cap) { cap *= 2; f->pts = realloc(f->pts, cap * sizeof *f->pts); }
            f->pts[n++] = t;
            if (f->pkt->flags & AV_PKT_FLAG_KEY) {
                if (nk == kcap) { kcap *= 2; keypts = realloc(keypts, kcap * sizeof *keypts); }
                keypts[nk++] = t;
            }
        }
        av_packet_unref(f->pkt);
    }
    if (r != AVERROR_EOF) { free(keypts); set_err(err, errlen, "reading it through", r); goto fail; }
    if (n == 0 || nk == 0) { free(keypts); set_err(err, errlen, n ? "it has no keyframe" : "it has no frames", 0); goto fail; }
    qsort(f->pts, n, sizeof *f->pts, cmp64);
    f->frames = n;
    f->keys = malloc(nk * sizeof *f->keys);
    for (int64_t i = 0; i < nk; i++) f->keys[i] = frame_of(f, keypts[i]);
    free(keypts);
    qsort(f->keys, nk, sizeof *f->keys, cmp64);
    f->nkeys = nk;

    if (!(f->dec = avcodec_alloc_context3(codec))) { set_err(err, errlen, "out of memory", 0); goto fail; }
    if ((r = avcodec_parameters_to_context(f->dec, st->codecpar)) < 0) { set_err(err, errlen, "its decoder's settings", r); goto fail; }
    f->dec->thread_count = 0;
    f->dec->pkt_timebase = st->time_base;
    if ((r = avcodec_open2(f->dec, codec, NULL)) < 0) { set_err(err, errlen, "opening its decoder", r); goto fail; }
    f->frame = av_frame_alloc();
    f->want = want && *want ? av_get_pix_fmt(want) : f->dec->pix_fmt;
    if (f->want == AV_PIX_FMT_NONE) { set_err(err, errlen, "no such pixel format", 0); goto fail; }
    if ((r = av_seek_frame(f->fmt, f->stream, f->pts[0], AVSEEK_FLAG_BACKWARD)) < 0) { set_err(err, errlen, "going back to its start", r); goto fail; }

    AVRational rate = st->avg_frame_rate.num ? st->avg_frame_rate : st->r_frame_rate;
    info->frames = n;
    info->rate_num = rate.num;
    info->rate_den = rate.den ? rate.den : 1;
    info->width = f->dec->width;
    info->height = f->dec->height;
    info->pix_fmt = av_get_pix_fmt_name(f->want);
    info->gop = 0;
    for (int64_t i = 0; i < nk; i++) {
        int64_t len = (i + 1 < nk ? f->keys[i + 1] : n) - f->keys[i];
        if (len > info->gop) info->gop = len;
    }
    return f;
fail:
    lg_close(f);
    return NULL;
}

// The next frame out of the decoder, feeding it as needed: 0, AVERROR_EOF at the end, or
// an error.
static int next_frame(LgFile *f) {
    for (;;) {
        int r = avcodec_receive_frame(f->dec, f->frame);
        if (r != AVERROR(EAGAIN)) return r;
        if (f->ended) return AVERROR_EOF;
        r = av_read_frame(f->fmt, f->pkt);
        if (r == AVERROR_EOF) {
            f->ended = 1;
            avcodec_send_packet(f->dec, NULL);
            continue;
        }
        if (r < 0) return r;
        if (f->pkt->stream_index == f->stream) r = avcodec_send_packet(f->dec, f->pkt);
        av_packet_unref(f->pkt);
        if (r < 0 && r != AVERROR(EAGAIN) && r != AVERROR_INVALIDDATA) return r;
    }
}

// Decode from keyframe `key` (an index into keys) until frame n: 1 when there, 0 if it
// went past n without it (a picture before the keyframe that needs the one before), or an
// error.
static int decode_to(LgFile *f, int64_t n, int64_t key, int seek) {
    int r;
    if (seek) {
        if ((r = av_seek_frame(f->fmt, f->stream, f->pts[f->keys[key]], AVSEEK_FLAG_BACKWARD)) < 0) return r;
        avcodec_flush_buffers(f->dec);
        f->ended = 0;
        f->at = -1;
    }
    for (;;) {
        if ((r = next_frame(f)) < 0) return r == AVERROR_EOF ? 0 : r;
        int64_t t = f->frame->best_effort_timestamp;
        if (t == AV_NOPTS_VALUE) t = f->frame->pts;
        int64_t k = frame_of(f, t);
        if (k < 0) continue;
        f->at = k;
        if (k == n) return 1;
        if (k > n) return 0;
    }
}

// The keyframe at or before frame n: an index into keys.
static int64_t key_before(const LgFile *f, int64_t n) {
    int64_t lo = 0, hi = f->nkeys - 1, best = 0;
    while (lo <= hi) {
        int64_t mid = (lo + hi) / 2;
        if (f->keys[mid] <= n) { best = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return best;
}

// Frame n into `out`, `outlen` bytes: the bytes written, or a negative error.
long lg_frame(LgFile *f, int64_t n, uint8_t *out, long outlen, char *err, int errlen) {
    if (n < 0 || n >= f->frames) { set_err(err, errlen, "no such frame", 0); return -1; }
    int r = 0;
    int64_t key = key_before(f, n);
    // Decoding on from where it is, when n is ahead in the same run of frames.
    if (f->at >= 0 && n > f->at && f->keys[key] <= f->at + 1) r = decode_to(f, n, key, 0);
    // Else from the keyframe before it; a picture that needs the run before, from that.
    for (int64_t k = key, tries = 0; r == 0 && k >= 0 && tries < 3; k--, tries++) r = decode_to(f, n, k, 1);
    if (r < 0) { set_err(err, errlen, "decoding it", r); return -1; }
    if (r == 0) { set_err(err, errlen, "the decoder never gave it", 0); return -1; }
    AVFrame *src = f->frame;
    AVFrame *conv = NULL;
    if (src->format != f->want) {
        f->sws = sws_getCachedContext(f->sws, src->width, src->height, src->format, src->width, src->height, f->want, SWS_BICUBIC, NULL, NULL, NULL);
        if (!f->sws) { set_err(err, errlen, "converting its pixel format", 0); return -1; }
        conv = av_frame_alloc();
        conv->format = f->want;
        conv->width = src->width;
        conv->height = src->height;
        if ((r = av_frame_get_buffer(conv, 0)) < 0 || (r = sws_scale_frame(f->sws, conv, src)) < 0) {
            av_frame_free(&conv);
            set_err(err, errlen, "converting its pixel format", r);
            return -1;
        }
        src = conv;
    }
    int need = av_image_get_buffer_size(src->format, src->width, src->height, 1);
    if (need > outlen) { av_frame_free(&conv); set_err(err, errlen, "the buffer is too small", 0); return -1; }
    r = av_image_copy_to_buffer(out, (int)outlen, (const uint8_t *const *)src->data, src->linesize, src->format, src->width, src->height, 1);
    av_frame_free(&conv);
    if (r < 0) { set_err(err, errlen, "copying it out", r); return -1; }
    return r;
}

// The bytes a frame takes.
long lg_frame_bytes(const LgFile *f) {
    return av_image_get_buffer_size(f->want, f->dec->width, f->dec->height, 1);
}
