/* The file Android looks for as "the phone maker's driver": passes every question on to gl_driver.c. */
extern char *getenv(const char *);
__attribute__((visibility("default"))) void *eglGetProcAddress(const char *n) { static void *(*f)(const char *); if (!f) { unsigned long v = 0; const char *s = getenv("KITE_GL"); while (s && *s) { v = v * 16 + (*s <= '9' ? *s - '0' : *s - 'a' + 10); s++; } f = (void *)v; } return f ? f(n) : 0; }
