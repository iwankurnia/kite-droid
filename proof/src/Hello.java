/** Android's runtime alone: says where it runs, keeps a little data alive, then waits so that its memory can be read. */
public class Hello {
    public static void main(String[] a) throws Exception {
        System.out.println("vm=" + System.getProperty("java.vm.name") + " " + System.getProperty("java.vm.version") + " arch=" + System.getProperty("os.arch"));
        java.util.HashMap<Integer, String> m = new java.util.HashMap<>();
        for (int i = 0; i < 10000; i++) m.put(i, "n" + i);
        long t = System.nanoTime(), s = 0;
        for (int r = 0; r < 200; r++) for (int i = 0; i < 100000; i++) s += i ^ r;
        System.out.println("entries=" + m.size() + " loop_ms=" + (System.nanoTime() - t) / 1000000 + " sum=" + s);
        System.gc();
        System.out.println("READY"); System.out.flush();
        Thread.sleep(a.length > 0 ? Long.parseLong(a[0]) * 1000 : 20000);
    }
}
