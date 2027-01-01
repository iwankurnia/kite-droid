// kd_redirect_library on a library of tiny functions (redirect_fixture.c), with Android's own linker.
#include "../../../runtime/native/redirect.h"
#include "program.h"

#define check(true_thing, ...)                 \
    do {                                       \
        if (!(true_thing)) {                   \
            dprintf(1, "line %d: ", __LINE__); \
            dprintf(1, __VA_ARGS__);           \
            dprintf(1, "\n");                  \
            return 1;                          \
        }                                      \
    } while (0)

int kd_before(void);
int kd_first(void);
int kd_second(void);
int kd_after(void);
int kd_short(void);
int kd_host(void);

static int ours_first(void) { return 101; }
static int ours_second(void) { return 102; }
static int ours_short(void) { return 103; }
static int ours_host(void) { return 104; }

// The functions are reached through the library's table, as an app's code does.
static int (*volatile calls[])(void) = {kd_before, kd_first, kd_second, kd_after};

static int run(int argc, char **argv, char **environment) {
    (void)argc, (void)argv, (void)environment;
    const char *library = "libkd_redirect_fixture.so";
    char why[256];

    check(calls[0]() == 10 && calls[1]() == 1 && calls[2]() == 2 && calls[3]() == 20,
          "not what the fixture says");

    // Refused, and nothing is changed by a refusal, not even the entries that were fine.
    const struct kd_replacement too_short[] = {{"kd_first", ours_first}, {"kd_short", ours_short}};
    check(kd_redirect_library(library, too_short, 2, why, sizeof why) == -1, "a 3-byte function was taken");
    check(strstr(why, "kd_short") && strstr(why, "only 3 bytes"), "reason: %s", why);
    check(calls[1]() == 1, "kd_first changed although the request was refused");

    const struct kd_replacement overlapped[] = {{"kd_host", ours_host}};
    check(kd_redirect_library(library, overlapped, 1, why, sizeof why) == -1,
          "a function with a neighbour inside");
    check(strstr(why, "kd_host") && strstr(why, "kd_inside"), "reason: %s", why);

    const struct kd_replacement twice[] = {{"kd_first", ours_first}, {"kd_first", ours_second}};
    check(kd_redirect_library(library, twice, 2, why, sizeof why) == -1 && strstr(why, "twice"),
          "twice: %s", why);

    const struct kd_replacement absent[] = {{"kd_nothing", ours_first}};
    check(kd_redirect_library(library, absent, 1, why, sizeof why) == -1 && strstr(why, "kd_nothing"),
          "absent: %s", why);
    check(kd_redirect_library("libnot_loaded.so", absent, 1, why, sizeof why) == -1, "an unloaded library");

    // Two functions 8 bytes apart, both replaced: each jump is 5 bytes, so the second one is whole.
    const struct kd_replacement both[] = {{"kd_first", ours_first}, {"kd_second", ours_second}};
    check(kd_redirect_library(library, both, 2, why, sizeof why) == 0, "refused: %s", why);
    check(calls[1]() == 101, "kd_first gave %d", calls[1]());
    check(calls[2]() == 102, "kd_second gave %d", calls[2]());
    // Their neighbours are as they were.
    check(calls[0]() == 10, "kd_before gave %d", calls[0]());
    check(calls[3]() == 20, "kd_after gave %d", calls[3]());

    // A refusal's reason fits a small buffer, and ends in 0.
    char small[8];
    check(kd_redirect_library(library, absent, 1, small, sizeof small) == -1 && strlen(small) == 7,
          "small buffer");
    dprintf(1, "redirect ok\n");
    return 0;
}
