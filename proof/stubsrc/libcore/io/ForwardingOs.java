package libcore.io; public class ForwardingOs implements Os { protected ForwardingOs(Os o) { } public int getuid() { return 0; } public int geteuid() { return 0; } }
