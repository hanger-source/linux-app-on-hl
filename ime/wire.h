// Both ends are local arm64 processes. Keep the ABI independent of toolkit types.
#pragma once
#include <stdint.h>

enum { LAOH_IME_VERSION = 1, LAOH_TEXT_LIMIT = 65536 };
enum { LAOH_FOCUS = 1, LAOH_RELATIVE = 2 };
enum { LAOH_HELLO = 0, LAOH_MARK, LAOH_COMMIT, LAOH_CANCEL };

typedef struct {
    uint32_t version, generation, flags;
    int32_t x, y, width, height; // X11 pixels, root or window relative
} LAOHFocus;

typedef struct {
    uint32_t version, generation, action;
    uint32_t bytes, cursor; // UTF-8 payload follows. Cursor is a byte offset.
} LAOHEdit;
