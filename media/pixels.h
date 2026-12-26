// SPDX-License-Identifier: Apache-2.0
#ifndef LAOH_PIXELS_H
#define LAOH_PIXELS_H
#include "capture.h"
#include <CoreVideo/CoreVideo.h>

// Copy a delivered NV12 frame into one negotiated V4L2 slot. Any scratch
// storage belongs to the stream and is reused until it changes format.
bool MediaPixels(CVPixelBufferRef image, const Capture *v, uint8_t *dst, uint8_t **scratch);
#endif
