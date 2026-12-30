package org.kitedroid;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.Arrays;
import java.util.Comparator;
import java.util.Locale;

/**
 * As much of a test runner as is needed: runs every public method whose name starts with {@code test}, each
 * on a new object. Arguments: a part of a name to pick tests by (may be empty), then the test classes.
 * Leaves with 0 when all passed, 1 on a failure and 5 when the name picked nothing, as pytest does.
 */
public final class Runner {
    private Runner() {}

    public static void main(String[] args) throws ReflectiveOperationException {
        boolean asserting = false;
        assert asserting = true;
        if (!asserting) {
            System.out.println("assertions are off, so no test could fail: run with -ea");
            System.exit(1);
        }
        String wanted = args[0].toLowerCase(Locale.ROOT);
        int passed = 0;
        int failed = 0;
        for (String name : Arrays.copyOfRange(args, 1, args.length)) {
            Class<?> tests = Class.forName(name);
            Method[] methods = tests.getMethods();
            Arrays.sort(methods, Comparator.comparing(Method::getName));
            for (Method method : methods) {
                String title = tests.getSimpleName() + "." + method.getName();
                if (!method.getName().startsWith("test")
                        || !title.toLowerCase(Locale.ROOT).contains(wanted)) {
                    continue;
                }
                try {
                    method.invoke(tests.getConstructor().newInstance());
                    passed++;
                    System.out.println("ok   " + title);
                } catch (InvocationTargetException error) {
                    failed++;
                    System.out.println("FAIL " + title);
                    error.getCause().printStackTrace(System.out);
                }
            }
        }
        System.out.println(passed + " passed, " + failed + " failed");
        System.exit(failed > 0 ? 1 : passed == 0 ? 5 : 0);
    }
}
