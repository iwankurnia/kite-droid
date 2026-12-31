/* No window has a surface yet: there is no SurfaceFlinger to make one, and M2 makes our own.
 *
 * Android's libandroid_runtime asks libgui for what SurfaceFlinger would do. Preloaded, so these answers
 * are found before libgui's. Both are passed things that are not looked at: in C's calling convention a
 * function may leave them alone. The names are the ones the C++ compiler gave the methods.
 */

/* Android's status_t for NO_MEMORY, which is -ENOMEM. */
static const int no_memory = -12;

/* SurfaceComposerClient::createSurfaceChecked, for the surface of a window. libgui would answer "not
 * connected", which SurfaceControl throws as an IllegalStateException that ViewRootImpl does not catch.
 * "No memory for it" is the one answer ViewRootImpl expects: it goes on without a surface, lays the window
 * out as ever and draws nothing. */
__attribute__((visibility("default"))) int create_surface(void) __asm__(
    "_ZN7android21SurfaceComposerClient20createSurfaceChecked"
    "ERKNS_7String8EjjiPNS_2spINS_14SurfaceControlEEEiRKNS4_INS_7IBinderEEE"
    "RKNS_3gui13LayerMetadataEPj");

int create_surface(void) {
    return no_memory;
}

/* SurfaceComposerClient::Transaction::apply: hands changes of surfaces to SurfaceFlinger, and crashes
 * where there is none. No surface is there to change, so they are dropped. */
__attribute__((visibility("default"))) int apply_transaction(void) __asm__(
    "_ZN7android21SurfaceComposerClient11Transaction5applyEbb");

int apply_transaction(void) {
    return 0;
}
