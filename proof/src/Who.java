import libcore.io.*;
/** Who the app is: an ordinary Android app, not the box's user 0, which Android allows everything without asking. */
public class Who extends ForwardingOs {
    static final int UID = 10100; private Who(Os o) { super(o); } @Override public int getuid() { return UID; } @Override public int geteuid() { return UID; }
    static void start() { Libcore.os = new Who(Libcore.os); }
}
