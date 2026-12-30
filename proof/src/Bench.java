/** The same calculation from an ARM library and from an x86 library, timed. */
public class Bench {
    static native long run(int kind, int n);
    public static void go(String dir) { System.load(dir + "/libbench.so"); String[] k = {"whole numbers", "decimal numbers", "memory"}; int[] n = {200000000, 60000000, 60000000}; run(0, 1000); StringBuilder b = new StringBuilder("speed " + dir + ":"); for (int i = 0; i < 3; i++) { long best = Long.MAX_VALUE, v = 0; for (int j = 0; j < 3; j++) { long t = System.nanoTime(); v = run(i, n[i]); best = Math.min(best, System.nanoTime() - t); } b.append(" ").append(k[i]).append(" ").append(best / 1000000).append(" ms (").append(v).append(")"); } long t = System.nanoTime(); for (int i = 0; i < 1000000; i++) run(0, 0); System.out.println(b.append(" call ").append((System.nanoTime() - t) / 1000000).append(" ns")); System.out.flush(); }
}
