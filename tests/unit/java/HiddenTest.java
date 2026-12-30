package org.kitedroid;

import java.io.IOException;
import java.util.List;

/** {@link Hidden} on classes of our own, on the computer's Java. */
public final class HiddenTest {
    // Members to reach for; private, so that only Hidden gets at them.
    @SuppressWarnings("unused")
    private static class Base {
        private String secret = "of the base";
        private static final String FIXED = String.valueOf(1);
        private int mCounter;

        private static int twice(int number) {
            return 2 * number;
        }

        private String kind(Object thing) {
            return "object";
        }

        private String kind(String thing) {
            return "string";
        }

        private void fail(IOException error) throws IOException {
            throw error;
        }

        private long renamed(int a, String b) {
            return a;
        }
    }

    private static final class Child extends Base {}

    private interface Greets {
        default String greet() {
            return "hello";
        }
    }

    private static final class Guest implements Greets {}

    /** Nothing uses this class before {@code ApiCheck} is asked to set it up. */
    private static final class Untouched {
        @SuppressWarnings("unused")
        static final Hidden.Field<Base, String> GONE = Hidden.field(Base.class, "forgotten");
    }

    /** Its set-up fails: that has to be reported, not passed over. */
    private static final class Broken {
        static final int VALUE = Integer.parseInt("not a number");
    }

    public void testAPrivateFieldOfASuperclass() {
        Hidden.Field<Child, String> secret = Hidden.field(Child.class, "secret");
        Child child = new Child();
        equal("of the base", secret.get(child));
        secret.set(child, "changed");
        equal("changed", secret.get(child));
    }

    public void testAStaticMethod() {
        Hidden.Method<Child, Integer> twice = Hidden.method(Child.class, "twice", int.class);
        equal(14, twice.call(null, 7));
    }

    public void testTheParametersChooseTheMethod() {
        Hidden.Method<Base, String> ofObject = Hidden.method(Base.class, "kind", Object.class);
        Hidden.Method<Base, String> ofString = Hidden.method(Base.class, "kind", String.class);
        equal("object", ofObject.call(new Base(), "text"));
        equal("string", ofString.call(new Base(), "text"));
    }

    public void testAnInterfacesDefaultMethod() {
        Hidden.Method<Guest, String> greet = Hidden.method(Guest.class, "greet");
        equal("hello", greet.call(new Guest()));
    }

    public void testAStaticFinalFieldIsReadButNotWritten() {
        Hidden.Field<Base, String> fixed = Hidden.field(Base.class, "FIXED");
        equal("1", fixed.get(null));
        IllegalStateException error = thrown(IllegalStateException.class, () -> fixed.set(null, "2"));
        contains(error.getMessage(), "cannot write");
    }

    public void testAMissingFieldsMessage() {
        // Made without a fuss; it is the use that fails.
        Hidden.Field<Child, Integer> gone = Hidden.field(Child.class, "mCount");
        Hidden.MissingMember error = thrown(Hidden.MissingMember.class, () -> gone.get(new Child()));
        contains(error.getMessage(), "there is no field org.kitedroid.HiddenTest$Child.mCount");
        contains(error.getMessage(), "there is: int mCounter");
        thrown(Hidden.MissingMember.class, () -> gone.set(new Child(), 1));
    }

    public void testAMissingMethodsMessage() {
        Hidden.Method<Base, String> wrong = Hidden.method(Base.class, "kind", int.class);
        Hidden.MissingMember error = thrown(Hidden.MissingMember.class, () -> wrong.call(new Base(), 1));
        contains(error.getMessage(), "there is no method org.kitedroid.HiddenTest$Base.kind(int)");
        contains(error.getMessage(), "kind(java.lang.Object), kind(java.lang.String)");

        Hidden.Method<Base, Long> moved = Hidden.method(Base.class, "before", int.class, String.class);
        error = thrown(Hidden.MissingMember.class, () -> moved.call(new Base(), 1, "b"));
        contains(error.getMessage(), "there is: renamed(int, java.lang.String)");

        Hidden.Method<Base, Void> never = Hidden.method(Base.class, "vanished");
        error = thrown(Hidden.MissingMember.class, () -> never.call(new Base()));
        contains(error.getMessage(), "Base has nothing like it");
    }

    public void testTheOriginalExceptionComesThrough() {
        Hidden.Method<Base, Void> fail = Hidden.method(Base.class, "fail", IOException.class);
        IOException own = new IOException("its own");
        try {
            fail.call(new Base(), own);
            throw new AssertionError("nothing was thrown");
        } catch (Exception error) {
            // The very same object, not wrapped in anything.
            assert error == own : error;
        }
    }

    public void testEveryMissingHandleIsListed() {
        int before = Hidden.count();
        Hidden.field(Base.class, "lost");
        Hidden.method(Base.class, "lostToo");
        Hidden.field(Base.class, "secret");
        equal(before + 3, Hidden.count());
        String listed = messages(Hidden.missing());
        contains(listed, "HiddenTest$Base.lost");
        contains(listed, "HiddenTest$Base.lostToo()");
        assert !listed.contains("Base.secret") : listed;
    }

    public void testAClassNothingHasUsedIsCheckedToo() {
        assert !messages(Hidden.missing()).contains("forgotten");
        List<String> problems = ApiCheck.hidden(
                List.of("org/kitedroid/HiddenTest$Untouched"), HiddenTest.class.getClassLoader());
        contains(String.join("\n", problems), "there is no field org.kitedroid.HiddenTest$Base.forgotten");
    }

    public void testAClassThatCannotBeSetUpIsReported() {
        List<String> problems = ApiCheck.hidden(
                List.of("org/kitedroid/HiddenTest$Broken", "org/kitedroid/NotThere"),
                HiddenTest.class.getClassLoader());
        String all = String.join("\n", problems);
        contains(all, "HiddenTest$Broken cannot be set up");
        contains(all, "NotThere cannot be set up");
        contains(String.join("\n", ApiCheck.hidden(List.of(), null)), "no handle was checked");
    }

    private static String messages(List<Hidden.MissingMember> members) {
        return String.join("\n", members.stream().map(Throwable::getMessage).toList());
    }

    private static void equal(Object expected, Object actual) {
        assert expected.equals(actual) : "expected " + expected + ", got " + actual;
    }

    private static void contains(String text, String part) {
        assert text.contains(part) : "'" + part + "' is not in: " + text;
    }

    private static <E extends Throwable> E thrown(Class<E> expected, Runnable action) {
        try {
            action.run();
        } catch (Throwable error) {
            if (expected.isInstance(error)) {
                return expected.cast(error);
            }
            throw new AssertionError("expected " + expected.getSimpleName() + ", got " + error, error);
        }
        throw new AssertionError("expected " + expected.getSimpleName() + ", nothing was thrown");
    }
}
