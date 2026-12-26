// SPDX-License-Identifier: Apache-2.0
// Compile this translation unit against the same Linux arm64 UAPI as the
// clients. No libc calls, macOS types or embedded guest pointers cross here.
#include "capture.h"
#include <linux/errno.h>
#include <linux/videodev2.h>

_Static_assert(VIDIOC_DQBUF == HL_VIDEO_DQBUF, "Linux arm64 buffer ABI");
_Static_assert(sizeof(struct v4l2_format) == 208, "Linux arm64 format ABI");
#define COUNT(a) (sizeof(a) / sizeof((a)[0]))
#define CAPTURE V4L2_BUF_TYPE_VIDEO_CAPTURE
#define ZERO(p) __builtin_memset((p), 0, sizeof(*(p)))
static const struct v4l2_frmsize_discrete sizes[] = {
    {640, 480}, {320, 240}, {640, 360}, {1280, 720}, {1920, 1080}
};
static const uint32_t rates[] = {30, 24, 15};
static const struct { uint32_t code; char name[32]; } formats[] = {
    [NV12] = {V4L2_PIX_FMT_NV12, "NV12"},
    [I420] = {V4L2_PIX_FMT_YUV420, "I420"},
    [YUYV] = {V4L2_PIX_FMT_YUYV, "YUYV"},
    [UYVY] = {V4L2_PIX_FMT_UYVY, "UYVY"},
};

static int layout(uint32_t code) {
    for (unsigned i = 0; i < COUNT(formats); ++i)
        if (formats[i].code == code) return (int)i;
    return -1;
}

static uint64_t distance(uint64_t a, uint64_t b) { return a > b ? a - b : b - a; }

static unsigned nearest(uint32_t w, uint32_t h) {
    uint64_t best = UINT64_MAX;
    unsigned pick = 0;
    for (unsigned i = 0; i < COUNT(sizes); i++) {
        uint64_t d = distance(w, sizes[i].width) + distance(h, sizes[i].height);
        if (d < best) { best = d; pick = i; }
    }
    return pick;
}

static void set_format(Capture *v, unsigned size, int format) {
    v->width = sizes[size].width;
    v->height = sizes[size].height;
    v->layout = format < 0 ? NV12 : format;
    unsigned pixels = v->width * v->height;
    v->length = v->layout == NV12 || v->layout == I420 ? pixels * 3 / 2 : pixels * 2;
    v->stride = (v->length + 16383) & ~16383u;
}

void CaptureInit(Capture *v) {
    ZERO(v);
    v->fps = rates[0];
    set_format(v, 0, NV12);
}

int CaptureNext(const Capture *v, enum frame_state state) {
    int first = -1;
    for (unsigned i = 0; i < v->count; ++i)
        if (v->slots[i].state == state && (first < 0 || v->slots[i].order < v->slots[first].order))
            first = (int)i;
    return first;
}

void CaptureComplete(Capture *v, int index, uint64_t time_us) {
    Frame *frame = &v->slots[index];
    frame->sequence = v->sequence++;
    frame->time_us = time_us;
    frame->state = COMPLETE;
}

static int format_request(Capture *v, uint32_t cmd, struct v4l2_format *f) {
    if (f->type != CAPTURE) return EINVAL;
    struct v4l2_pix_format *p = &f->fmt.pix;
    Capture choice = *v;
    if (cmd != VIDIOC_G_FMT)
        set_format(&choice, nearest(p->width, p->height), layout(p->pixelformat));
    if (cmd == VIDIOC_S_FMT) {
        if (v->count) return EBUSY;
        *v = choice;
    }
    ZERO(f);
    f->type = CAPTURE;
    *p = (struct v4l2_pix_format){
        .width = choice.width, .height = choice.height,
        .pixelformat = formats[choice.layout].code, .field = V4L2_FIELD_NONE,
        .bytesperline = choice.width * ((choice.layout == YUYV || choice.layout == UYVY) ? 2 : 1),
        .sizeimage = choice.length,
        .colorspace = choice.height >= 720 ? V4L2_COLORSPACE_REC709 : V4L2_COLORSPACE_SMPTE170M,
        .quantization = V4L2_QUANTIZATION_LIM_RANGE
    };
    return 0;
}

static int buffer_request(Capture *v, uint32_t cmd, struct v4l2_buffer *b) {
    if (b->type != CAPTURE) return EINVAL;
    unsigned i = b->index;
    if (cmd != VIDIOC_QUERYBUF && b->memory != V4L2_MEMORY_MMAP) return EINVAL;
    if (cmd == VIDIOC_DQBUF) {
        if (v->fault) return EIO;
        if (!v->running) return EINVAL;
        int ready = CaptureNext(v, COMPLETE);
        if (ready < 0) return EAGAIN;
        i = (unsigned)ready;
    }
    if (i >= v->count) return EINVAL;
    Frame *slot = &v->slots[i];
    if (cmd == VIDIOC_QBUF) {
        if (slot->state != FREE) return EINVAL;
        *slot = (Frame){ .state = QUEUED, .mapped = slot->mapped, .order = ++v->order };
    }
    *b = (struct v4l2_buffer){
        .index = i, .type = CAPTURE, .memory = V4L2_MEMORY_MMAP,
        .length = v->stride, .m.offset = i * v->stride, .field = V4L2_FIELD_NONE,
        .flags = V4L2_BUF_FLAG_TIMESTAMP_MONOTONIC | (slot->mapped ? V4L2_BUF_FLAG_MAPPED : 0)
    };
    if (slot->state == QUEUED) b->flags |= V4L2_BUF_FLAG_QUEUED;
    if (slot->state == COMPLETE) {
        b->bytesused = v->length;
        b->sequence = slot->sequence;
        b->timestamp.tv_sec = slot->time_us / 1000000;
        b->timestamp.tv_usec = slot->time_us % 1000000;
        if (cmd == VIDIOC_DQBUF) slot->state = FREE;
        else b->flags |= V4L2_BUF_FLAG_DONE;
    }
    return 0;
}

int CaptureControl(Capture *v, hl_video_request *r, enum camera_action *action) {
    uint32_t cmd = r->command;
    void *data = r->data;
    *action = CONFIGURE;
    switch (cmd) {
    case HL_VIDEO_MAP: {
        uint64_t i = r->map.offset / v->stride;
        if (i >= v->count || r->map.offset % v->stride || r->map.length != v->stride)
            return EINVAL;
        v->slots[i].mapped = 1;
        *action = MAP_FRAME;
        return 0;
    }
    case VIDIOC_QUERYCAP: {
        const uint32_t caps = V4L2_CAP_VIDEO_CAPTURE | V4L2_CAP_STREAMING;
        *(struct v4l2_capability *)data = (struct v4l2_capability){
            .driver = "laoh", .card = "Mac Camera", .bus_info = "platform:laoh",
            .version = 6 << 16 | 1 << 8, .capabilities = caps | V4L2_CAP_DEVICE_CAPS, .device_caps = caps
        };
        return 0;
    }
    case VIDIOC_ENUMINPUT: {
        struct v4l2_input *input = data;
        if (input->index) return EINVAL;
        *input = (struct v4l2_input){ .name = "Mac Camera", .type = V4L2_INPUT_TYPE_CAMERA };
        return 0;
    }
    case VIDIOC_G_INPUT: *(uint32_t *)data = 0; return 0;
    case VIDIOC_S_INPUT: return *(uint32_t *)data ? EINVAL : 0;
    case VIDIOC_ENUM_FMT: {
        struct v4l2_fmtdesc *f = data;
        unsigned i = f->index;
        if (i >= COUNT(formats) || f->type != CAPTURE) return EINVAL;
        *f = (struct v4l2_fmtdesc){ .type = CAPTURE, .index = i, .pixelformat = formats[i].code };
        __builtin_memcpy(f->description, formats[i].name, sizeof(f->description));
        return 0;
    }
    case VIDIOC_ENUM_FRAMESIZES: {
        struct v4l2_frmsizeenum *s = data;
        if (layout(s->pixel_format) < 0 || s->index >= COUNT(sizes)) return EINVAL;
        s->type = V4L2_FRMSIZE_TYPE_DISCRETE;
        s->discrete = sizes[s->index];
        return 0;
    }
    case VIDIOC_ENUM_FRAMEINTERVALS: {
        struct v4l2_frmivalenum *s = data;
        unsigned i = nearest(s->width, s->height);
        if (s->index >= COUNT(rates) || layout(s->pixel_format) < 0 ||
            sizes[i].width != s->width || sizes[i].height != s->height) return EINVAL;
        s->type = V4L2_FRMIVAL_TYPE_DISCRETE;
        s->discrete = (struct v4l2_fract){1, rates[s->index]};
        return 0;
    }
    case VIDIOC_S_FMT: case VIDIOC_TRY_FMT: case VIDIOC_G_FMT:
        return format_request(v, cmd, data);
    case VIDIOC_S_PARM: case VIDIOC_G_PARM: {
        struct v4l2_streamparm *p = data;
        if (p->type != CAPTURE) return EINVAL;
        if (cmd == VIDIOC_S_PARM) {
            struct v4l2_fract f = p->parm.capture.timeperframe;
            unsigned fps = f.numerator ? f.denominator / f.numerator : rates[0];
            v->fps = rates[0];
            for (unsigned i = 1; fps && i < COUNT(rates); ++i)
                if (distance(fps, rates[i]) < distance(fps, v->fps)) v->fps = rates[i];
        }
        ZERO(p);
        p->type = CAPTURE;
        p->parm.capture.capability = V4L2_CAP_TIMEPERFRAME;
        p->parm.capture.timeperframe = (struct v4l2_fract){1, v->fps};
        return 0;
    }
    case VIDIOC_REQBUFS: {
        struct v4l2_requestbuffers *b = data;
        if (b->type != CAPTURE || b->memory != V4L2_MEMORY_MMAP) return EINVAL;
        if (v->running) return EBUSY;
        v->count = b->count > MAX_FRAMES ? MAX_FRAMES : b->count;
        __builtin_memset(v->slots, 0, sizeof(v->slots));
        *b = (struct v4l2_requestbuffers){ .count = v->count, .type = CAPTURE,
            .memory = V4L2_MEMORY_MMAP, .capabilities = V4L2_BUF_CAP_SUPPORTS_MMAP };
        *action = ALLOCATE;
        return 0;
    }
    case VIDIOC_QUERYBUF: case VIDIOC_QBUF: case VIDIOC_DQBUF:
        return buffer_request(v, cmd, data);
    case VIDIOC_STREAMON: case VIDIOC_STREAMOFF: {
        if (*(uint32_t *)data != CAPTURE) return EINVAL;
        if (cmd == VIDIOC_STREAMON) {
            if (v->running) return 0;
            if (CaptureNext(v, QUEUED) < 0) return EINVAL;
            *action = START;
            v->sequence = 0;
            v->fault = 0;
        } else {
            *action = STOP;
            v->running = v->fault = 0;
            for (unsigned i = 0; i < v->count; i++) v->slots[i].state = FREE;
        }
        return 0;
    }
    case VIDIOC_CROPCAP: {
        struct v4l2_cropcap *c = data;
        if (c->type != CAPTURE) return EINVAL;
        c->bounds = c->defrect = (struct v4l2_rect){0, 0, v->width, v->height};
        c->pixelaspect = (struct v4l2_fract){1, 1};
        return 0;
    }
    case VIDIOC_G_CROP: case VIDIOC_S_CROP: {
        struct v4l2_crop *c = data;
        if (c->type != CAPTURE) return EINVAL;
        if (cmd == VIDIOC_S_CROP && (c->c.left || c->c.top || c->c.width != v->width ||
                                     c->c.height != v->height)) return EINVAL;
        c->c = (struct v4l2_rect){0, 0, v->width, v->height};
        return 0;
    }
    case VIDIOC_QUERYCTRL: case VIDIOC_QUERY_EXT_CTRL: case VIDIOC_G_CTRL:
    case VIDIOC_S_CTRL: case VIDIOC_ENUMSTD:
        return EINVAL;
    default:
        return ENOTTY;
    }
}
