// SPDX-License-Identifier: Apache-2.0
/* Native command-line entry for applications that explicitly run xdg-open.
 * Use the same session service as GIO. Its reply includes Mac acceptance.
 * Only the runtime libraries are needed at link time (Linux arm64 ABI). */
typedef struct sd_bus sd_bus;
typedef struct sd_bus_error sd_bus_error;
typedef struct sd_bus_message sd_bus_message;
extern int sd_bus_open_user(sd_bus **);
extern int sd_bus_set_method_call_timeout(sd_bus *, unsigned long);
extern int sd_bus_call_method(sd_bus *, const char *, const char *, const char *,
                              const char *, sd_bus_error *, sd_bus_message **,
                              const char *, ...);
extern sd_bus *sd_bus_close_unref(sd_bus *);
extern int strncasecmp(const char *, const char *, unsigned long);
extern int __libc_start_main(int (*)(int, char **, char **), int, char **,
                             void *, void *, void *, void *);

static int run(int argc, char **argv, char **env) {
    (void)env;
    if (argc != 2 || (strncasecmp(argv[1], "https://", 8) &&
                      strncasecmp(argv[1], "http://", 7))) return 1;
    sd_bus *bus = 0;
    if (sd_bus_open_user(&bus) < 0) return 4;
    int rc = sd_bus_set_method_call_timeout(bus, 10000000);
    if (rc >= 0)
        rc = sd_bus_call_method(bus, "io.github.laoh.Browser", "/io/github/laoh/Browser",
                                "org.freedesktop.Application", "Open", 0, 0,
                                "asa{sv}", 1, argv[1], 0);
    sd_bus_close_unref(bus);
    return rc < 0 ? 4 : 0;
}

__asm__(".text\n.global _start\n_start:\nmov x0, sp\nbl start\nbrk #0\n");
void start(long *stack) {
    __libc_start_main(run, (int)stack[0], (char **)(stack + 1), 0, 0, 0, stack);
    __builtin_unreachable();
}
