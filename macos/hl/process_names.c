// SPDX-License-Identifier: Apache-2.0
#include "process_names.h"

#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/param.h>
#include <sys/stat.h>
#include <sys/sysctl.h>

// One Mac process per guest process. Registrations come from the host
// launcher in profile order. Only numeric file identities cross a fork.
static char app[NAME_MAX + 1], role[NAME_MAX + 1];
static char images[LAOH_MAX_IMAGES][42]; // two decimal uint64s and ':'
static unsigned image_count;
static char title[2 * MAXCOMLEN];
static char *args_start;
static size_t args_size;

int laoh_name_option(int argc, char **argv) {
    if (!strcmp(argv[0], "--host-name")) {
        if (argc < 3 || *app || !*argv[1] || !*argv[2] ||
            strchr(argv[1], '/') || strchr(argv[2], '/') ||
            strlcpy(app, argv[1], sizeof(app)) >= sizeof(app) ||
            strlcpy(role, argv[2], sizeof(role)) >= sizeof(role))
            return -1;
        return 3;
    }
    if (!strcmp(argv[0], "--host-image")) {
        if (argc < 2 || !*app || image_count == LAOH_MAX_IMAGES)
            return -1;
        const char *key = argv[1];
        size_t split = strspn(key, "0123456789");
        if (!split || split > 20 || key[split] != ':')
            return -1;
        const char *inode = key + split + 1;
        size_t length = strspn(inode, "0123456789");
        if (!length || length > 20 || inode[length])
            return -1;
        for (unsigned i = 0; i < image_count; i++)
            if (!strcmp(key, images[i]))
                return -1;
        strlcpy(images[image_count++], key, sizeof(images[0]));
        return 2;
    }
    return 0;
}

static int image_index(const char *path) {
    struct stat st;
    if (image_count && stat(path, &st) == 0) {
        char key[sizeof(images[0])];
        snprintf(key, sizeof(key), "%llu:%llu",
                 (unsigned long long)st.st_dev, (unsigned long long)st.st_ino);
        for (unsigned i = 0; i < image_count; i++)
            if (!strcmp(key, images[i]))
                return (int)i;
    }
    return -1;
}

static size_t name_bytes(const char *s, size_t limit) {
    size_t n = strnlen(s, limit);
    while (n && ((unsigned char)s[n] & 0xc0) == 0x80)
        n--;
    return n;
}

static void publish_name(void) {
    // Keep part of each field in the Darwin long name. The short name
    // comes from the executable the installer created in Contents/Helpers.
    const size_t budget = sizeof(title) - 2;
    size_t suffix = name_bytes(role, budget - name_bytes(app, budget / 3));
    size_t prefix = name_bytes(app, budget - suffix);
    snprintf(title, sizeof(title), "%.*s-%.*s", (int)prefix, app, (int)suffix, role);
    if (sysctlbyname("kern.procname", NULL, NULL, title, strlen(title)) < 0)
        perror("setting application process name");
    setprogname(title);
    if (args_size > strlen(title)) {
        memset(args_start, 0, args_size);
        memcpy(args_start, title, strlen(title));
    }
}

int laoh_name_start(int argc, char **argv, const char *entry) {
    if (!*app)
        return 0;
    if (entry && image_count && (strcmp(role, "main") || image_index(entry) != 0))
        return -1;
    // Called once, after the launcher has copied the guest arguments.
    // Only use contiguous argument storage. Leave the environment intact.
    args_start = argv[0];
    for (int i = 0; i < argc && argv[i] == args_start + args_size; i++)
        args_size += strlen(argv[i]) + 1;
    publish_name();
    return 1;
}

int laoh_name_child_args(char **out) {
    if (!*app)
        return 0;
    int n = 0;
    out[n++] = "--host-name";
    out[n++] = app;
    out[n++] = role;
    for (unsigned i = 0; i < image_count; i++) {
        out[n++] = "--host-image";
        out[n++] = images[i];
    }
    return n;
}

void laoh_name_exec(const char *resolved, const char *requested) {
    if (!*app)
        return;
    // Match the resolved file, including binds and /proc/self/exe. A
    // system executable can share its basename with a bundled program.
    int index = image_index(resolved);
    if (index == 0)
        strlcpy(role, "main", sizeof(role));
    else if (index > 0)
        snprintf(role, sizeof(role), "helper%d", index);
    else {
        const char *path = image_count ? resolved : requested;
        const char *slash = strrchr(path, '/');
        const char *base = slash ? slash + 1 : path;
        if (!*base || strpbrk(base, "\r\n\t"))
            return;
        strlcpy(role, base, sizeof(role));
    }
    publish_name();
}
