#define _GNU_SOURCE

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#include <wayland-client.h>
#include "wlr-layer-shell-unstable-v1-client-protocol.h"

static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct wl_output *output;
static struct zwlr_layer_shell_v1 *layer_shell;

static int output_width;
static int output_height;
static int output_refresh;
static int output_scale_factor = 1;

static struct wl_surface *surface;
static struct zwlr_layer_surface_v1 *layer_surface;
static struct wl_buffer *buffer;

static int configured;
static volatile sig_atomic_t running = 1;
static struct wl_callback *frame_callback;

static int frames_in_window;
static long long window_start_ns;
static long long last_frame_ns;
static long long interval_sum_ns;
static long long interval_max_ns;
static int interval_count;
static long long total_frames;
static long long window_ns = 1000000000LL;
static double sample_interval_seconds = 1.0;

static long long now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

static void output_geometry(void *data, struct wl_output *out, int32_t x, int32_t y,
                            int32_t physical_width, int32_t physical_height,
                            int32_t subpixel, const char *make, const char *model,
                            int32_t transform)
{
    (void)data; (void)out; (void)x; (void)y;
    (void)physical_width; (void)physical_height; (void)subpixel;
    (void)make; (void)model; (void)transform;
}

static void output_mode(void *data, struct wl_output *out, uint32_t flags,
                        int32_t width, int32_t height, int32_t refresh)
{
    (void)data; (void)out;
    if (flags & WL_OUTPUT_MODE_CURRENT) {
        output_width = width;
        output_height = height;
        output_refresh = refresh;
    }
}

static void output_done(void *data, struct wl_output *out)
{
    (void)data; (void)out;
}

static void output_scale_event(void *data, struct wl_output *out, int32_t factor)
{
    (void)data; (void)out;
    output_scale_factor = factor;
}

static void output_name(void *data, struct wl_output *out, const char *name)
{
    (void)data; (void)out; (void)name;
}

static void output_description(void *data, struct wl_output *out, const char *description)
{
    (void)data; (void)out; (void)description;
}

static const struct wl_output_listener output_listener = {
    .geometry = output_geometry,
    .mode = output_mode,
    .done = output_done,
    .scale = output_scale_event,
    .name = output_name,
    .description = output_description,
};

static void registry_global(void *data, struct wl_registry *registry, uint32_t name,
                            const char *interface, uint32_t version)
{
    (void)data;
    if (strcmp(interface, wl_compositor_interface.name) == 0) {
        compositor = wl_registry_bind(registry, name, &wl_compositor_interface,
                                      version < 4 ? version : 4);
    } else if (strcmp(interface, wl_shm_interface.name) == 0) {
        shm = wl_registry_bind(registry, name, &wl_shm_interface, 1);
    } else if (strcmp(interface, zwlr_layer_shell_v1_interface.name) == 0) {
        layer_shell = wl_registry_bind(registry, name, &zwlr_layer_shell_v1_interface,
                                       version < 4 ? version : 4);
    } else if (strcmp(interface, wl_output_interface.name) == 0 && !output) {
        output = wl_registry_bind(registry, name, &wl_output_interface,
                                  version < 4 ? version : 4);
        wl_output_add_listener(output, &output_listener, NULL);
    }
}

static void registry_global_remove(void *data, struct wl_registry *registry, uint32_t name)
{
    (void)data; (void)registry; (void)name;
}

static const struct wl_registry_listener registry_listener = {
    .global = registry_global,
    .global_remove = registry_global_remove,
};

static struct wl_buffer *make_buffer(int width, int height)
{
    int stride = width * 4;
    int size = stride * height;
    int fd = memfd_create("wayland-fps", MFD_CLOEXEC);
    if (fd < 0) {
        perror("memfd_create");
        return NULL;
    }
    if (ftruncate(fd, size) < 0) {
        perror("ftruncate");
        close(fd);
        return NULL;
    }
    void *data = mmap(NULL, (size_t)size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (data == MAP_FAILED) {
        perror("mmap");
        close(fd);
        return NULL;
    }
    memset(data, 0, (size_t)size);
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, size);
    struct wl_buffer *buf = wl_shm_pool_create_buffer(
        pool, 0, width, height, stride, WL_SHM_FORMAT_ARGB8888);
    wl_shm_pool_destroy(pool);
    munmap(data, (size_t)size);
    close(fd);
    return buf;
}

static void layer_surface_configure(void *data,
                                    struct zwlr_layer_surface_v1 *layer_surface,
                                    uint32_t serial, uint32_t width, uint32_t height)
{
    (void)data; (void)width; (void)height;
    zwlr_layer_surface_v1_ack_configure(layer_surface, serial);
    configured = 1;
}

static void layer_surface_closed(void *data, struct zwlr_layer_surface_v1 *layer_surface)
{
    (void)data; (void)layer_surface;
    running = 0;
}

static const struct zwlr_layer_surface_v1_listener layer_surface_listener = {
    .configure = layer_surface_configure,
    .closed = layer_surface_closed,
};

static void frame_done(void *data, struct wl_callback *callback, uint32_t time);

static const struct wl_callback_listener frame_listener = {
    .done = frame_done,
};

static void schedule_frame(void)
{
    frame_callback = wl_surface_frame(surface);
    wl_callback_add_listener(frame_callback, &frame_listener, NULL);
    wl_surface_damage(surface, 0, 0, 1, 1);
    wl_surface_commit(surface);
}

static void frame_done(void *data, struct wl_callback *callback, uint32_t time)
{
    (void)data; (void)time;
    wl_callback_destroy(callback);
    frame_callback = NULL;

    long long now = now_ns();
    if (last_frame_ns != 0) {
        long long interval = now - last_frame_ns;
        interval_sum_ns += interval;
        if (interval > interval_max_ns) interval_max_ns = interval;
        interval_count++;
    }
    last_frame_ns = now;
    frames_in_window++;
    total_frames++;

    if (window_start_ns == 0) {
        window_start_ns = now;
    } else if (now - window_start_ns >= window_ns) {
        double elapsed = (double)(now - window_start_ns) / 1e9;
        double fps = frames_in_window / elapsed;
        double avg_ms = interval_count ? (double)interval_sum_ns / interval_count / 1e6 : 0.0;
        double max_ms = (double)interval_max_ns / 1e6;
        printf("FPS: %6.1f  frame avg: %6.2f ms  max: %6.2f ms  samples: %3d\n",
               fps, avg_ms, max_ms, frames_in_window);
        fflush(stdout);
        frames_in_window = 0;
        window_start_ns = now;
        interval_sum_ns = 0;
        interval_max_ns = 0;
        interval_count = 0;
    }

    if (running) {
        schedule_frame();
    }
}

static void handle_signal(int signum)
{
    (void)signum;
    running = 0;
}


static struct wl_display *connect_wayland(void)
{
    char runtime[256];
    if (!getenv("XDG_RUNTIME_DIR")) {
        snprintf(runtime, sizeof(runtime), "/run/user/%u", (unsigned)getuid());
        if (access(runtime, R_OK | X_OK) == 0) {
            setenv("XDG_RUNTIME_DIR", runtime, 1);
        }
    }

    if (getenv("WAYLAND_SOCKET")) {
        return wl_display_connect(NULL);
    }

    if (getenv("WAYLAND_DISPLAY")) {
        struct wl_display *display = wl_display_connect(NULL);
        if (display) {
            return display;
        }
    }

    const char *runtime_dir = getenv("XDG_RUNTIME_DIR");
    if (!runtime_dir) {
        return wl_display_connect(NULL);
    }

    /* Prefer the Wayland display that owns the active Umbriel IPC socket. */
    DIR *dir = opendir(runtime_dir);
    if (dir) {
        struct dirent *ent;
        while ((ent = readdir(dir)) != NULL) {
            const char *name = ent->d_name;
            const char *prefix = "umbriel-wayland-";
            const char *suffix = ".sock";
            size_t prefix_len = strlen(prefix);
            size_t suffix_len = strlen(suffix);
            size_t name_len = strlen(name);
            if (name_len <= prefix_len + suffix_len ||
                strncmp(name, prefix, prefix_len) != 0 ||
                strcmp(name + name_len - suffix_len, suffix) != 0) {
                continue;
            }
            char display_name[256];
            if (name_len - suffix_len >= sizeof(display_name)) {
                continue;
            }
            snprintf(display_name, sizeof(display_name), "wayland-%.*s",
                     (int)(name_len - prefix_len - suffix_len), name + prefix_len);
            struct wl_display *display = wl_display_connect(display_name);
            if (display) {
                setenv("WAYLAND_DISPLAY", display_name, 1);
                closedir(dir);
                return display;
            }
        }
        closedir(dir);
    }

    /* Fall back to any live wayland-N socket in the runtime directory. */
    dir = opendir(runtime_dir);
    if (dir) {
        struct dirent *ent;
        while ((ent = readdir(dir)) != NULL) {
            const char *name = ent->d_name;
            if (strncmp(name, "wayland-", 8) != 0 || strchr(name + 8, '.') ||
                strchr(name + 8, '-')) {
                continue;
            }
            struct wl_display *display = wl_display_connect(name);
            if (display) {
                setenv("WAYLAND_DISPLAY", name, 1);
                closedir(dir);
                return display;
            }
        }
        closedir(dir);
    }

    return wl_display_connect(NULL);
}

static void usage(const char *argv0)
{
    printf("Usage: %s [-i SECONDS] [SECONDS]\n"
           "\n"
           "Print the Wayland presentation rate every SECONDS (default: 1).\n"
           "SECONDS may be fractional, from 0.05 to 3600.\n"
           "\n"
           "Options:\n"
           "  -i, --interval SECONDS   report interval in seconds\n"
           "  -h, --help               show this help\n",
           argv0);
}

static int parse_interval(const char *value, double *result)
{
    char *end = NULL;
    errno = 0;
    double seconds = strtod(value, &end);
    if (errno != 0 || end == value || *end != '\0' || !isfinite(seconds) ||
        seconds < 0.05 || seconds > 3600.0) {
        return -1;
    }
    *result = seconds;
    return 0;
}

int main(int argc, char **argv)
{
    for (int i = 1; i < argc; i++) {
        const char *arg = argv[i];
        const char *value = NULL;
        if (strcmp(arg, "-h") == 0 || strcmp(arg, "--help") == 0) {
            usage(argv[0]);
            return 0;
        } else if (strcmp(arg, "-i") == 0 || strcmp(arg, "--interval") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "wayland-fps: %s requires a value\n", arg);
                return 2;
            }
            value = argv[++i];
        } else if (strncmp(arg, "--interval=", 11) == 0) {
            value = arg + 11;
        } else if (arg[0] == '-') {
            fprintf(stderr, "wayland-fps: unknown option: %s\n", arg);
            usage(argv[0]);
            return 2;
        } else {
            value = arg;
        }
        if (parse_interval(value, &sample_interval_seconds) != 0) {
            fprintf(stderr, "wayland-fps: invalid interval '%s' (expected 0.05 to 3600 seconds)\n", value);
            return 2;
        }
    }
    window_ns = (long long)llround(sample_interval_seconds * 1e9);

    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = handle_signal;
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);

    struct wl_display *display = connect_wayland();
    if (!display) {
        fprintf(stderr, "wayland-fps: cannot connect to Wayland display\n");
        return 1;
    }
    printf("display: %s  runtime: %s\n",
           getenv("WAYLAND_SOCKET") ? "(socket)" :
           (getenv("WAYLAND_DISPLAY") ? getenv("WAYLAND_DISPLAY") : "(default)"),
           getenv("XDG_RUNTIME_DIR") ? getenv("XDG_RUNTIME_DIR") : "(unset)");

    struct wl_registry *registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &registry_listener, NULL);
    wl_display_roundtrip(display);
    wl_display_roundtrip(display);

    if (!compositor || !shm || !layer_shell) {
        fprintf(stderr, "wayland-fps: missing wl_compositor, wl_shm or zwlr_layer_shell_v1\n");
        return 2;
    }

    if (output_width && output_height) {
        printf("output: %dx%d  mode refresh: %.3f Hz  scale: %d  interval: %.2f s\n",
               output_width, output_height, output_refresh / 1000.0,
               output_scale_factor, sample_interval_seconds);
    }

    surface = wl_compositor_create_surface(compositor);
    layer_surface = zwlr_layer_shell_v1_get_layer_surface(
        layer_shell, surface, output, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, "fps-probe");
    zwlr_layer_surface_v1_set_size(layer_surface, 1, 1);
    zwlr_layer_surface_v1_set_anchor(layer_surface,
        ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP | ZWLR_LAYER_SURFACE_V1_ANCHOR_RIGHT);
    zwlr_layer_surface_v1_set_exclusive_zone(layer_surface, -1);
    zwlr_layer_surface_v1_set_keyboard_interactivity(
        layer_surface, ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_NONE);
    zwlr_layer_surface_v1_add_listener(layer_surface, &layer_surface_listener, NULL);
    wl_surface_commit(surface);

    while (running && !configured && wl_display_dispatch(display) != -1) {
    }
    if (!running) {
        return 0;
    }

    buffer = make_buffer(1, 1);
    if (!buffer) {
        return 3;
    }
    wl_surface_attach(surface, buffer, 0, 0);
    wl_surface_damage(surface, 0, 0, 1, 1);
    schedule_frame();

    while (running && wl_display_dispatch(display) != -1) {
    }

    if (frame_callback) {
        wl_callback_destroy(frame_callback);
    }
    wl_buffer_destroy(buffer);
    zwlr_layer_surface_v1_destroy(layer_surface);
    wl_surface_destroy(surface);
    if (layer_shell) zwlr_layer_shell_v1_destroy(layer_shell);
    if (shm) wl_shm_destroy(shm);
    if (compositor) wl_compositor_destroy(compositor);
    wl_display_disconnect(display);
    return 0;
}