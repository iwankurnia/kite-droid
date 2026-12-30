/* A PipeWire connection an app may have: made by the door, cut down to the cameras (or to nothing else), then given away as an open file.
   After the cut the connection can never see or ask for anything more: not the screen, not the microphone, not other apps' sound. */
#include <pipewire/pipewire.h>
#include <stdio.h>
#include <string.h>
#define E __attribute__((visibility("default")))
struct find { struct pw_main_loop *l; int seq, done, n; struct pw_permission p[40]; };
static void on_done(void *u, uint32_t id, int seq) { struct find *f = u; if (id == PW_ID_CORE && seq == f->seq) { f->done = 1; pw_main_loop_quit(f->l); } }
static void on_error(void *u, uint32_t id, int seq, int res, const char *m) { fprintf(stderr, "camera connection: %s\n", m); pw_main_loop_quit(((struct find *)u)->l); }
static void on_global(void *u, uint32_t id, uint32_t perm, const char *type, uint32_t v, const struct spa_dict *d) {
    struct find *f = u; if (!d || f->n > 36) return; const char *c = spa_dict_lookup(d, PW_KEY_MEDIA_CLASS), *r = spa_dict_lookup(d, PW_KEY_MEDIA_ROLE), *n = spa_dict_lookup(d, PW_KEY_FACTORY_NAME);
    if (!strcmp(type, PW_TYPE_INTERFACE_Node) && c && !strcmp(c, "Video/Source") && r && !strcmp(r, "Camera")) f->p[f->n++] = PW_PERMISSION_INIT(id, PW_PERM_R | PW_PERM_X);
    if (!strcmp(type, PW_TYPE_INTERFACE_Factory) && n && !strcmp(n, "client-node")) f->p[f->n++] = PW_PERMISSION_INIT(id, PW_PERM_R);
}
/* Returns an open file, or below zero. *CAMERAS says how many it can see. */
E int kr_camera(const char *app, int *cameras) {
    static int once; if (!once++) pw_init(0, 0); struct find f = {.n = 1}; f.p[0] = PW_PERMISSION_INIT(PW_ID_CORE, PW_PERM_RWX); f.l = pw_main_loop_new(0); struct pw_context *x = pw_context_new(pw_main_loop_get_loop(f.l), 0, 0); int fd = -1; *cameras = 0;
    struct pw_core *c = x ? pw_context_connect(x, pw_properties_new("pipewire.access.portal.app_id", app, "pipewire.access.portal.media_roles", "Camera", PW_KEY_APP_NAME, app, NULL), 0) : 0; if (!c) goto out;
    static const struct pw_core_events ce = {PW_VERSION_CORE_EVENTS, .done = on_done, .error = on_error}; static const struct pw_registry_events re = {PW_VERSION_REGISTRY_EVENTS, .global = on_global}; struct spa_hook h = {0}, g = {0};
    pw_core_add_listener(c, &h, &ce, &f); struct pw_registry *r = pw_core_get_registry(c, PW_VERSION_REGISTRY, 0); pw_registry_add_listener(r, &g, &re, &f); f.seq = pw_core_sync(c, PW_ID_CORE, 0); pw_main_loop_run(f.l); spa_hook_remove(&g); pw_proxy_destroy((void *)r);
    if (f.done) { *cameras = f.n - 2; f.p[f.n++] = PW_PERMISSION_INIT(PW_ID_ANY, 0); pw_client_update_permissions(pw_core_get_client(c), f.n, f.p); f.done = 0; f.seq = pw_core_sync(c, PW_ID_CORE, 0); pw_main_loop_run(f.l); if (f.done) fd = pw_core_steal_fd(c); } spa_hook_remove(&h); pw_core_disconnect(c);
out: if (x) pw_context_destroy(x); pw_main_loop_destroy(f.l); return fd;
}
