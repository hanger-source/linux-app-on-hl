/* Off-screen ARM64 XCB test. The Debian runtime contains the shared
 * libraries but no development headers. Use their Linux LP64 ABI. */
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
typedef struct xcb_connection_t Conn;
typedef struct { u32 sequence; } Cookie;
typedef struct { u32 *root; int remaining, index; } Screens;
extern Conn *xcb_connect(const char *, int *);
extern int xcb_connection_has_error(Conn *);
extern const void *xcb_get_setup(Conn *);
extern Screens xcb_setup_roots_iterator(const void *);
extern u32 xcb_generate_id(Conn *);
extern Cookie xcb_create_pixmap_checked(Conn *, u8, u32, u32, u16, u16);
extern Cookie xcb_create_gc_checked(Conn *, u32, u32, u32, const void *);
extern Cookie xcb_shm_create_segment(Conn *, u32, u32, u8);
extern u8 *xcb_shm_create_segment_reply(Conn *, Cookie, u8 **);
extern int *xcb_shm_create_segment_reply_fds(Conn *, u8 *);
extern void *mmap(void *, unsigned long, int, int, int, long);
extern int munmap(void *, unsigned long);
extern int close(int);
extern int strcmp(const char *, const char *);
extern Cookie xcb_shm_attach_checked(Conn *, u32, u32, u8);
extern Cookie xcb_shm_detach_checked(Conn *, u32);
extern Cookie xcb_shm_put_image_checked(Conn *, u32, u32, u16, u16, u16, u16,
    u16, u16, short, short, u8, u8, u8, u32, u32);
extern u8 *xcb_request_check(Conn *, Cookie);
extern Cookie xcb_get_image(Conn *, u8, u32, short, short, u16, u16, u32);
extern void *xcb_get_image_reply(Conn *, Cookie, void *);
extern int xcb_get_image_data_length(const void *);
extern u8 *xcb_get_image_data(const void *);
extern void xcb_disconnect(Conn *);
extern void free(void *);
extern int shmget(int, unsigned long, int);
extern void *shmat(int, const void *, int);
extern int shmdt(const void *);
extern int shmctl(int, int, void *);
extern int printf(const char *, ...);
extern int __libc_start_main(int (*)(int, char **, char **), int, char **,
                             void *, void *, void *, void *);

enum { WIDTH = 1512, HEIGHT = 886, PIXELS = WIDTH * HEIGHT,
       BAD_ACCESS = 10, PROT_READ_WRITE = 3, MAP_SHARED = 1,
       IPC_PRIVATE = 0, IPC_CREAT = 01000, IPC_RMID = 0, Z_PIXMAP = 2 };

static int checked(Conn *c, Cookie request, const char *action) {
    u8 *err = xcb_request_check(c, request);
    if (!err) return !xcb_connection_has_error(c);
    printf("%s failed, X11 error %u\n", action, (unsigned)err[1]);
    free(err);
    return 0;
}

/* Qt checks the old SysV transport even when it will use MIT-SHM 1.2.
 * Exercise exactly its attach / mark-for-removal / X attach sequence. */
static int probe(Conn *c, unsigned size, int allowed) {
    int id = shmget(IPC_PRIVATE, size, IPC_CREAT | 0600);
    if (id < 0) return 0;
    void *p = shmat(id, 0, 0);
    if (shmctl(id, IPC_RMID, 0) || p == (void *)-1) return 0;
    u32 seg = xcb_generate_id(c);
    u8 *err = xcb_request_check(c, xcb_shm_attach_checked(c, seg, id, 0));
    int ok = allowed ? !err : err && err[1] == BAD_ACCESS;
    if (!ok || xcb_connection_has_error(c))
        printf("unexpected %u-byte probe result, X11 error %d\n", size, err ? err[1] : 0);
    if (!err && !checked(c, xcb_shm_detach_checked(c, seg), "detach probe")) ok = 0;
    free(err);
    return !shmdt(p) && ok && !xcb_connection_has_error(c);
}

static int run(int argc, char **argv, char **env) {
    (void)env;
    int outside = argc == 2 && !strcmp(argv[1], "--outside");
    if (argc != 1 && !outside) return 1;
    Conn *c = xcb_connect(0, 0);
    if (!c || xcb_connection_has_error(c)) {
        printf("XCB connection failed\n");
        return 2;
    }
    if (!probe(c, 2, 0) || !probe(c, 1, !outside)) return 7;
    if (outside) {
        printf("unrelated session denied\n");
        xcb_disconnect(c);
        return 0;
    }
    printf("only the one-byte probe accepted\n");
    Screens screens = xcb_setup_roots_iterator(xcb_get_setup(c));
    if (!screens.remaining) return 3;
    u32 pix = xcb_generate_id(c), gc = xcb_generate_id(c);
    if (!checked(c, xcb_create_pixmap_checked(c, 24, pix, *screens.root,
                     WIDTH, HEIGHT), "create pixmap") ||
        !checked(c, xcb_create_gc_checked(c, gc, pix, 0, 0), "create GC")) return 4;

    /* Transfer two distinct full-size frames via SCM_RIGHTS. Only read back
     * our own off-screen pixmap, never an application window or the screen. */
    u32 seg = xcb_generate_id(c);
    u8 *err = 0;
    u8 *allocation = xcb_shm_create_segment_reply(c,
        xcb_shm_create_segment(c, seg, PIXELS * 4, 0), &err);
    if (err || !allocation || allocation[1] != 1) return 5;
    int fd = *xcb_shm_create_segment_reply_fds(c, allocation);
    u32 *pixels = mmap(0, PIXELS * 4, PROT_READ_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    free(allocation);
    if (pixels == (void *)-1) return 6;
    int failure = 0;
    for (unsigned frame = 1; !failure && frame <= 2; ++frame) {
        for (unsigned i = 0; i < PIXELS; ++i)
            pixels[i] = ((frame * 0x421002u) ^ (i * 17u)) & 0xffffff;
        if (!checked(c, xcb_shm_put_image_checked(c, pix, gc, WIDTH, HEIGHT,
                0, 0, WIDTH, HEIGHT, 0, 0, 24, Z_PIXMAP, 0, seg, 0),
                "put image")) { failure = 8; break; }
        void *reply = xcb_get_image_reply(c,
            xcb_get_image(c, Z_PIXMAP, pix, 0, 0, WIDTH, HEIGHT, ~0u), 0);
        if (!reply || xcb_get_image_data_length(reply) != PIXELS * 4) {
            free(reply); failure = 9; break;
        }
        const u32 *out = (const u32 *)xcb_get_image_data(reply);
        unsigned mismatch = 0;
        for (unsigned i = 0; i < PIXELS; ++i)
            if ((out[i] & 0xffffff) != pixels[i]) ++mismatch;
        free(reply);
        printf("frame %u, %u pixels, %u mismatches\n", frame, PIXELS, mismatch);
        if (mismatch) failure = 10;
    }
    if (!checked(c, xcb_shm_detach_checked(c, seg), "detach")) failure = 11;
    if (munmap(pixels, PIXELS * 4)) failure = 12;
    xcb_disconnect(c);
    return failure;
}

void start(long *stack);
void _start(void);
__asm__(".text\n.global _start\n_start:\nmov x0, sp\nbl start\nbrk #0\n");
void start(long *stack) {
    __libc_start_main(run, (int)stack[0], (char **)(stack + 1), 0, 0, 0, stack);
    __builtin_unreachable();
}
