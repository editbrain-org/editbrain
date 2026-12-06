// A small C layer over libavcodec so the Rust side never depends on FFmpeg's struct
// layouts, which change between releases. One decoder decodes one intraframe packet
// at a time and copies the planes into a tightly packed caller buffer.

#include <libavcodec/avcodec.h>
#include <libavutil/imgutils.h>
#include <libavutil/pixdesc.h>
#include <string.h>

typedef struct EbDecoder {
    AVCodecContext *ctx;
    AVPacket *pkt;
    AVFrame *frame;
} EbDecoder;

typedef struct EbFrameInfo {
    int width;
    int height;
    const char *pix_fmt;
} EbFrameInfo;

static void set_err(char *err, int errlen, const char *what, int code) {
    char buf[AV_ERROR_MAX_STRING_SIZE] = {0};
    if (code) av_strerror(code, buf, sizeof buf);
    snprintf(err, errlen, "%s%s%s", what, code ? ": " : "", buf);
}

// `extra` (`extra_len` bytes, or NULL) is the stream's codec configuration from its
// container, and `width` by `height` its frames (0 if not known): some codecs need them
// to open (FFV1).
EbDecoder *eb_dec_open(const char *codec_name, int threads, const uint8_t *extra, int extra_len, int width, int height, unsigned tag, char *err, int errlen) {
    // Only errors in the log: a decoder opened with no container beside it says, each
    // time one is made, what it had to work out from the first frame (ProRes: "Unknown
    // prores profile", "picture resolution change"), which is no fault.
    av_log_set_level(AV_LOG_ERROR);
    const AVCodec *codec = avcodec_find_decoder_by_name(codec_name);
    if (!codec) {
        set_err(err, errlen, "no such decoder", 0);
        return NULL;
    }
    EbDecoder *d = av_mallocz(sizeof *d);
    d->ctx = avcodec_alloc_context3(codec);
    d->pkt = av_packet_alloc();
    d->frame = av_frame_alloc();
    if (!d->ctx || !d->pkt || !d->frame) {
        set_err(err, errlen, "out of memory", 0);
        goto fail;
    }
    d->ctx->thread_count = threads;
    // What the container calls the stream, where the decoder goes by it (ProRes 4444
    // decodes to 12 bits only when told it is 4444: "ap4h").
    d->ctx->codec_tag = tag;
    d->ctx->width = width;
    d->ctx->height = height;
    if (extra && extra_len > 0) {
        d->ctx->extradata = av_mallocz(extra_len + AV_INPUT_BUFFER_PADDING_SIZE);
        if (!d->ctx->extradata) {
            set_err(err, errlen, "out of memory", 0);
            goto fail;
        }
        memcpy(d->ctx->extradata, extra, extra_len);
        d->ctx->extradata_size = extra_len;
    }
    // Intraframe: slices of one frame decode in parallel; no frame threading delay.
    d->ctx->thread_type = FF_THREAD_SLICE;
    int r = avcodec_open2(d->ctx, codec, NULL);
    if (r < 0) {
        set_err(err, errlen, "avcodec_open2", r);
        goto fail;
    }
    return d;
fail:
    avcodec_free_context(&d->ctx);
    av_packet_free(&d->pkt);
    av_frame_free(&d->frame);
    av_free(d);
    return NULL;
}

void eb_dec_close(EbDecoder *d) {
    if (!d) return;
    avcodec_free_context(&d->ctx);
    av_packet_free(&d->pkt);
    av_frame_free(&d->frame);
    av_free(d);
}

// Decode one packet. With out == NULL, only fills info (used to size the buffer).
// Returns the bytes written to out, or a negative value on error.
long eb_dec_decode(EbDecoder *d, const uint8_t *data, int size, uint8_t *out, long outlen,
                   EbFrameInfo *info, char *err, int errlen) {
    int r = av_new_packet(d->pkt, size);  // adds the zeroed padding decoders need
    if (r < 0) {
        set_err(err, errlen, "av_new_packet", r);
        return -1;
    }
    memcpy(d->pkt->data, data, size);
    r = avcodec_send_packet(d->ctx, d->pkt);
    av_packet_unref(d->pkt);
    if (r < 0) {
        set_err(err, errlen, "avcodec_send_packet", r);
        return -1;
    }
    r = avcodec_receive_frame(d->ctx, d->frame);
    if (r < 0) {
        set_err(err, errlen, "avcodec_receive_frame", r);
        return -1;
    }
    AVFrame *f = d->frame;
    info->width = f->width;
    info->height = f->height;
    info->pix_fmt = av_get_pix_fmt_name(f->format);
    long need = av_image_get_buffer_size(f->format, f->width, f->height, 1);
    long written = 0;
    if (out) {
        if (outlen < need) {
            set_err(err, errlen, "output buffer too small", 0);
            av_frame_unref(f);
            return -2;
        }
        r = av_image_copy_to_buffer(out, (int)outlen, (const uint8_t *const *)f->data, f->linesize,
                                    f->format, f->width, f->height, 1);
        if (r < 0) {
            set_err(err, errlen, "av_image_copy_to_buffer", r);
            av_frame_unref(f);
            return -1;
        }
        written = r;
    } else {
        written = need;
    }
    av_frame_unref(f);
    return written;
}
