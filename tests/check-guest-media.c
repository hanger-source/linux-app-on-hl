// SPDX-License-Identifier: Apache-2.0
// Standalone manual test only. Default mode enumerates, maps and releases
// the camera, and plays digital silence. Explicit --camera or --microphone
// asks for a single physical input. Keep this out of app startup checks.
// Never send, persist or print any captured content.
#include <alsa/asoundlib.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <libudev.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <pulse/simple.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr,"media line %d: %s (errno %d)\n",__LINE__,#x,errno); exit(1); } } while (0)

static void enumerate(void) {
    DIR *dir = opendir("/dev");
    CHECK(dir);
    int seen = 0;
    for (struct dirent *ent; (ent = readdir(dir));)
        if (!strcmp(ent->d_name, "video0") && ent->d_type == DT_CHR) seen++;
    closedir(dir);
    printf("video entries %d\n", seen);
    CHECK(seen == 1);
    struct udev *udev = udev_new();
    CHECK(udev);
    struct udev_enumerate *list = udev_enumerate_new(udev);
    CHECK(list);
    CHECK(udev_enumerate_add_match_subsystem(list, "video4linux") >= 0);
    int rc = udev_enumerate_scan_devices(list);
    if (rc < 0) errno = -rc;
    CHECK(rc >= 0);
    seen = 0;
    struct udev_list_entry *e;
    udev_list_entry_foreach(e, udev_enumerate_get_list_entry(list)) {
        struct udev_device *d = udev_device_new_from_syspath(udev, udev_list_entry_get_name(e));
        CHECK(d);
        const char *name = udev_device_get_devnode(d);
        const char *caps = udev_device_get_property_value(d,"ID_V4L_CAPABILITIES");
        if (name && !strcmp(name,"/dev/video0") && caps && strstr(caps,":capture:")) ++seen;
        udev_device_unref(d);
    }
    udev_enumerate_unref(list);
    udev_unref(udev);
    printf("udev cameras %d\n", seen);
    CHECK(seen == 1);

    // A helper process may enumerate before the call process opens a
    // stream. Both an inherited handle and a fresh open must still work.
    int fd = open("/dev/video0", O_RDWR | O_NONBLOCK | O_CLOEXEC);
    CHECK(fd >= 0);
    int copy = dup(fd);
    CHECK(copy >= 0 && !close(fd));
    pid_t child = fork();
    CHECK(child >= 0);
    struct v4l2_capability cap;
    if (child == 0) {
        CHECK(ioctl(copy, VIDIOC_QUERYCAP, &cap) == 0);
        int fresh = open("/dev/video0", O_RDONLY);
        CHECK(fresh >= 0 && ioctl(fresh, VIDIOC_QUERYCAP, &cap) == 0);
        _exit(0);
    }
    int status;
    CHECK(waitpid(child, &status, 0) == child && WIFEXITED(status) && !WEXITSTATUS(status));
    CHECK(ioctl(copy, VIDIOC_QUERYCAP, &cap) == 0);
    close(copy);
}

static void camera(int capture, unsigned code, unsigned width, unsigned height) {
    int fd = open("/dev/video0", O_RDWR | O_NONBLOCK | O_CLOEXEC);
    CHECK(fd >= 0);
    struct stat st;
    CHECK(fstat(fd,&st) == 0 && S_ISCHR(st.st_mode) && major(st.st_rdev) == 81);
    struct v4l2_capability cap = {0};
    CHECK(ioctl(fd, VIDIOC_QUERYCAP, &cap) == 0);
    CHECK((cap.device_caps & (V4L2_CAP_VIDEO_CAPTURE | V4L2_CAP_STREAMING)) ==
          (V4L2_CAP_VIDEO_CAPTURE | V4L2_CAP_STREAMING));
    struct v4l2_format fmt = {.type = V4L2_BUF_TYPE_VIDEO_CAPTURE};
    fmt.fmt.pix.width = width;
    fmt.fmt.pix.height = height;
    fmt.fmt.pix.pixelformat = code;
    CHECK(ioctl(fd, VIDIOC_S_FMT, &fmt) == 0);
    CHECK(fmt.fmt.pix.width == width && fmt.fmt.pix.height == height && fmt.fmt.pix.pixelformat == code);
    struct v4l2_requestbuffers req = {.type = fmt.type, .memory = V4L2_MEMORY_MMAP, .count = 3};
    CHECK(ioctl(fd, VIDIOC_REQBUFS, &req) == 0 && req.count == 3);
    unsigned char *data[3];
    unsigned length[3];
    for (int i = 0; i < 3; ++i) {
        struct v4l2_buffer b = {.type=fmt.type, .memory=req.memory, .index=i};
        CHECK(ioctl(fd, VIDIOC_QUERYBUF, &b) == 0 && b.length >= fmt.fmt.pix.sizeimage);
        length[i] = b.length;
        data[i] = mmap(NULL, b.length, PROT_READ | PROT_WRITE, MAP_SHARED, fd, b.m.offset);
        CHECK(data[i] != MAP_FAILED);
        data[i][0] = (unsigned char)(i + 1);
        CHECK(ioctl(fd, VIDIOC_QBUF, &b) == 0);
        CHECK(ioctl(fd, VIDIOC_QBUF, &b) == -1 && errno == EINVAL);
    }
    CHECK(data[0][0] == 1 && data[1][0] == 2 && data[2][0] == 3);
    CHECK(mmap(NULL, length[0], PROT_READ, MAP_SHARED, fd, 4096) == MAP_FAILED && errno == EINVAL);
    struct pollfd pfd = {fd, POLLIN, 0};
    CHECK(poll(&pfd, 1, 0) == 0);
    if (capture) {
        CHECK(ioctl(fd, VIDIOC_STREAMON, &fmt.type) == 0);
        uint64_t last = 0;
        for (unsigned k = 0; k < 12; ++k) {
            CHECK(poll(&pfd, 1, 5000) > 0 && (pfd.revents & POLLIN));
            struct v4l2_buffer b = {.type = fmt.type, .memory = req.memory};
            CHECK(ioctl(fd, VIDIOC_DQBUF, &b) == 0);
            CHECK(b.index < req.count && b.bytesused == fmt.fmt.pix.sizeimage && b.sequence == k);
            uint64_t stamp = b.timestamp.tv_sec * 1000000ULL + b.timestamp.tv_usec;
            CHECK(stamp > last);
            last = stamp;
            CHECK(ioctl(fd, VIDIOC_QBUF, &b) == 0);
        }
        CHECK(ioctl(fd, VIDIOC_STREAMOFF, &fmt.type) == 0);
        CHECK(poll(&pfd, 1, 0) == 0);
    }
    for (int i = 0; i < 3; ++i) CHECK(munmap(data[i], length[i]) == 0);
    req.count = 0;
    CHECK(ioctl(fd, VIDIOC_REQBUFS, &req) == 0);
    close(fd);
    printf("V4L2 %.4s %ux%u frames=%d released\n", (char *)&code, width, height, capture ? 12 : 0);
}

static void audio(int capture) {
    pa_sample_spec spec = { PA_SAMPLE_S16LE, 44100, 2 };
    int error;
    int16_t silent[4410 * 2] = {0};
    pa_simple *out = pa_simple_new(NULL, "Media check", PA_STREAM_PLAYBACK, NULL, "Silence", &spec, NULL, NULL, &error);
    if (!out) fprintf(stderr,"Playback open error %d\n", error);
    CHECK(out);
    CHECK(pa_simple_write(out,silent,sizeof(silent),&error) == 0);
    CHECK(pa_simple_drain(out,&error) == 0);
    pa_simple_free(out);
    puts("PulseAudio playback drained");
    snd_pcm_t *pcm = NULL;
    CHECK(snd_pcm_open(&pcm, "default", SND_PCM_STREAM_PLAYBACK, 0) == 0);
    CHECK(snd_pcm_set_params(pcm, SND_PCM_FORMAT_S16_LE, SND_PCM_ACCESS_RW_INTERLEAVED, 2, 44100, 1, 60000) == 0);
    CHECK(snd_pcm_writei(pcm,silent,4410) > 0);
    CHECK(snd_pcm_drain(pcm) == 0);
    snd_pcm_close(pcm);
    puts("ALSA playback drained");
    if (capture) {
        spec = (pa_sample_spec){PA_SAMPLE_S16LE, 16000, 1};
        pa_buffer_attr attr = { .maxlength = 3200, .fragsize = 320 };
        pa_simple *input = pa_simple_new(NULL, "Media check", PA_STREAM_RECORD, NULL, "Input", &spec, NULL, &attr, &error);
        CHECK(input);
        int16_t samples[160];
        for (int i = 0; i < 30; ++i)
            CHECK(pa_simple_read(input, samples, sizeof(samples), &error) == 0);
        explicit_bzero(samples, sizeof(samples));
        pa_simple_free(input);
        puts("PulseAudio input 4800 frames released");
    }
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc == 2 && !strcmp(argv[1],"--microphone")) {
        audio(1);
        return 0;
    }
    int capture = argc == 2 && !strcmp(argv[1],"--camera");
    CHECK(argc == 1 || capture);
    enumerate();
    camera(capture, V4L2_PIX_FMT_NV12, 640, 480);
    if (!capture) {
        camera(0, V4L2_PIX_FMT_YUV420, 320, 240);
        camera(0, V4L2_PIX_FMT_YUYV, 1280, 720);
        camera(0, V4L2_PIX_FMT_UYVY, 640, 360);
        audio(0);
    }
    return 0;
}
