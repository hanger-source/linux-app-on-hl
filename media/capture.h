// SPDX-License-Identifier: Apache-2.0
#ifndef LAOH_CAPTURE_H
#define LAOH_CAPTURE_H
#include "video_wire.h"

enum { MAX_FRAMES = 8 };
enum pixel_layout { NV12, I420, YUYV, UYVY };
enum frame_state { FREE, QUEUED, COMPLETE };
enum camera_action { CONFIGURE, MAP_FRAME, ALLOCATE, START, STOP };

typedef struct {
    enum frame_state state;
    unsigned mapped, sequence;
    uint64_t order, time_us;
} Frame;

typedef struct {
    uint32_t width, height, fps;
    enum pixel_layout layout;
    unsigned length, stride, count, sequence, running, fault;
    uint64_t order;
    Frame slots[MAX_FRAMES];
} Capture;

void CaptureInit(Capture *v);
int CaptureControl(Capture *v, hl_video_request *request, enum camera_action *action);
int CaptureNext(const Capture *v, enum frame_state state);
void CaptureComplete(Capture *v, int index, uint64_t time_us);

#endif
