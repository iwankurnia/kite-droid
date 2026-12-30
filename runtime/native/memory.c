// How the kernel treats this process's memory. Preloaded, so that it is said before Android fills its heaps.
#include "bionic.h"

enum { NO_HUGE_PAGES = 41 };  // linux/prctl.h: PR_SET_THP_DISABLE

// Many desktops' kernels round memory up to pages of 2 MB for every program. Android does not count on it,
// and it cost an idle app up to 13 MB (T58). It holds for every process this one starts. A kernel that
// refuses leaves an app that works and only takes more, so there is nothing to do about a failure.
__attribute__((constructor)) static void no_huge_pages(void) {
    prctl(NO_HUGE_PAGES, 1, 0, 0, 0);
}
