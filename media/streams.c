// SPDX-License-Identifier: Apache-2.0
// Follow the actual microphone source. Listing devices, playback and
// recording the monitor of the output must never open the physical mic.
#include <pulse/pulseaudio.h>
#include <stdbool.h>
#include <stdio.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

static pa_mainloop *loop;
static pa_context *context;
static int control;
static int active = -1;
static unsigned char request;
static uint32_t microphone = PA_INVALID_INDEX;
static bool denied;

static void failed(void) {
    pa_mainloop_quit(loop, 1);
}

static void submit(pa_operation *op) {
    if (!op) failed();
    else pa_operation_unref(op);
}

static void reject_recording(pa_context *c, const pa_source_output_info *stream,
                            int end, void *data) {
    (void)data;
    if (end < 0) failed();
    if (denied && stream && stream->source == microphone && !stream->corked)
        submit(pa_context_kill_source_output(c, stream->index, NULL, NULL));
}

static void source(pa_context *c, const pa_source_info *info, int end, void *data) {
    (void)data;
    if (end < 0) failed();
    if (!info) return;
    microphone = info->index;
    int running = info->state == PA_SOURCE_RUNNING;
    if (active != running) {
        if (running && ++request >= 254) request = 1;
        const unsigned char event = running ? request : 0;
        if (write(control, &event, 1) != 1) { failed(); return; }
        if (active == -1) {
            puts("Microphone observer ready");
            fflush(stdout);
        }
        active = running;
        denied = false;
    }
    if (denied)
        submit(pa_context_get_source_output_info_list(c, reject_recording, NULL));
}

static void refresh(pa_context *c) {
    submit(pa_context_get_source_info_by_name(c, "macos_input", source, NULL));
}

static void change(pa_context *c, pa_subscription_event_type_t event,
                   uint32_t index, void *data) {
    (void)data;
    if ((event & PA_SUBSCRIPTION_EVENT_FACILITY_MASK) == PA_SUBSCRIPTION_EVENT_SOURCE
        && index != microphone) return;
    refresh(c);
}

static void subscribed(pa_context *c, int ok, void *data) {
    (void)data;
    if (!ok) { failed(); return; }
    refresh(c);
}

static void state(pa_context *c, void *data) {
    (void)data;
    pa_context_state_t current = pa_context_get_state(c);
    if (!PA_CONTEXT_IS_GOOD(current)) failed();
    else if (current == PA_CONTEXT_READY) {
        pa_context_set_subscribe_callback(c, change, NULL);
        submit(pa_context_subscribe(c, PA_SUBSCRIPTION_MASK_SOURCE |
            PA_SUBSCRIPTION_MASK_SOURCE_OUTPUT, subscribed, NULL));
    }
}

static void reject_playback(pa_context *c, const pa_sink_input_info *stream,
                            int end, void *data) {
    (void)data;
    if (end < 0) failed();
    if (stream) submit(pa_context_kill_sink_input(c, stream->index, NULL, NULL));
}

static void result(pa_mainloop_api *api, pa_io_event *ev, int fd,
                   pa_io_event_flags_t events, void *data) {
    (void)api; (void)ev; (void)data;
    unsigned char reply;
    if (!(events & PA_IO_EVENT_INPUT) || read(fd, &reply, 1) != 1) {
        failed();
        return;
    }
    if (!reply) {
        pa_mainloop_quit(loop, 0);
    } else if (reply == 255 || reply == 254) {
        submit(pa_context_suspend_sink_by_name(context, "macos_output", reply == 255, NULL, NULL));
        if (reply == 255)
            submit(pa_context_get_sink_input_info_list(context, reject_playback, NULL));
    } else if (active == 1 && reply == request) {
        denied = true;
        refresh(context);
    }
}

int main(void) {
    struct sockaddr_un endpoint = {.sun_family = AF_UNIX, .sun_path = "/run/av/control"};
    control = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (control < 0 || connect(control, (struct sockaddr *)&endpoint, sizeof(endpoint)) < 0)
        return 1;
    loop = pa_mainloop_new();
    if (!loop) return 1;
    pa_mainloop_api *api = pa_mainloop_get_api(loop);
    context = pa_context_new(api, "Mac audio routing");
    if (!context || !api->io_new(api, control, PA_IO_EVENT_INPUT, result, NULL)) return 1;
    pa_context_set_state_callback(context, state, NULL);
    if (pa_context_connect(context, NULL, PA_CONTEXT_NOAUTOSPAWN, NULL) < 0) return 1;
    int status = 1;
    pa_mainloop_run(loop, &status);
    pa_context_unref(context);
    pa_mainloop_free(loop);
    close(control);
    return status;
}
