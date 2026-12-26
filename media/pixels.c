// SPDX-License-Identifier: Apache-2.0
#include "pixels.h"
#include <Accelerate/Accelerate.h>
#include <arm_neon.h>

static bool fill(CVPixelBufferRef image, const Capture *v, uint8_t *dst, uint8_t **scratch) {
    size_t w = v->width, h = v->height;
    size_t sw = CVPixelBufferGetWidthOfPlane(image, 0);
    size_t sh = CVPixelBufferGetHeightOfPlane(image, 0);
    size_t ys = CVPixelBufferGetBytesPerRowOfPlane(image, 0);
    size_t cs = CVPixelBufferGetBytesPerRowOfPlane(image, 1);
    uint8_t *y = CVPixelBufferGetBaseAddressOfPlane(image, 0);
    uint8_t *uv = CVPixelBufferGetBaseAddressOfPlane(image, 1);
    if (!y || !uv || !sw || !sh || !w || !h || (w % 32) ||
        CVPixelBufferGetWidthOfPlane(image, 1) < sw / 2 ||
        CVPixelBufferGetHeightOfPlane(image, 1) < sh / 2) return false;

    // Centre-crop on a chroma boundary, preserving the requested aspect
    // ratio even when the camera offers only a different native preset.
    if (sw * h > sh * w) {
        size_t crop = (sh * w / h) & ~1ul;
        size_t left = ((sw - crop) / 2) & ~1ul;
        y += left;
        uv += left;
        sw = crop;
    } else if (sw * h < sh * w) {
        size_t crop = (sw * h / w) & ~1ul;
        size_t top = ((sh - crop) / 2) & ~1ul;
        y += top * ys;
        uv += (top / 2) * cs;
        sh = crop;
    }
    size_t pixels = w * h;
    if (sw != w || sh != h) {
        uint8_t *scaled = dst;
        if (v->layout != NV12) {
            if (!*scratch) *scratch = malloc(pixels * 3 / 2);
            if (!*scratch) return false;
            scaled = *scratch;
        }
        vImage_Buffer inY = { y, sh, sw, ys }, outY = { scaled, h, w, w };
        vImage_Buffer inUV = { uv, sh / 2, sw / 2, cs };
        vImage_Buffer outUV = { scaled + pixels, h / 2, w / 2, w };
        if (vImageScale_Planar8(&inY, &outY, NULL, kvImageNoFlags) ||
            vImageScale_CbCr8(&inUV, &outUV, NULL, kvImageNoFlags)) return false;
        if (v->layout == NV12) return true;
        y = scaled;
        uv = scaled + pixels;
        ys = cs = w;
    }
    if (v->layout == NV12 || v->layout == I420) {
        for (size_t row = 0; row < h; ++row)
            memcpy(dst + row * w, y + row * ys, w);
        for (size_t row = 0; row < h / 2; ++row) {
            uint8_t *src = uv + row * cs;
            if (v->layout == NV12) {
                memcpy(dst + pixels + row * w, src, w);
            } else {
                uint8_t *u = dst + pixels + row * (w / 2);
                uint8_t *cr = u + pixels / 4;
                for (size_t x = 0; x < w; x += 32) {
                    uint8x16x2_t pair = vld2q_u8(src + x);
                    vst1q_u8(u + x / 2, pair.val[0]);
                    vst1q_u8(cr + x / 2, pair.val[1]);
                }
            }
        }
    } else {
        unsigned c = v->layout == YUYV ? 1 : 0;
        for (size_t row = 0; row < h; ++row) {
            for (size_t x = 0; x < w; x += 16) {
                uint8x16x2_t pair;
                pair.val[c] = vld1q_u8(uv + (row / 2) * cs + x);
                pair.val[1 - c] = vld1q_u8(y + row * ys + x);
                vst2q_u8(dst + 2 * (row * w + x), pair);
            }
        }
    }
    return true;
}

bool MediaPixels(CVPixelBufferRef image, const Capture *v, uint8_t *dst, uint8_t **scratch) {
    if (!image || CVPixelBufferGetPixelFormatType(image) != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
        CVPixelBufferGetPlaneCount(image) != 2 ||
        CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly)) return false;
    bool ok = fill(image, v, dst, scratch);
    CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    return ok;
}
