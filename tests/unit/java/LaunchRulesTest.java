package org.kitedroid;

import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.stream.Collectors;
import org.kitedroid.screens.LaunchRules;
import org.kitedroid.screens.LaunchRules.Decision;
import org.kitedroid.screens.LaunchRules.Kind;
import org.kitedroid.screens.LaunchRules.Mode;
import org.kitedroid.screens.LaunchRules.Request;
import org.kitedroid.screens.LaunchRules.Task;

/**
 * {@link LaunchRules} on tasks written by hand. A task is written bottom first, as "Main List Detail"; a
 * screen's name is its activity, and {@code "Main'"} a second screen of the activity Main.
 */
public final class LaunchRulesTest {
    private static final String APP = "org.example";

    private record Screen(String label, Mode mode, Object asked) implements LaunchRules.Placed {
        @Override
        public String name() {
            return label.replace("'", "");
        }
    }

    private final List<Task<Screen>> tasks = new ArrayList<>();

    // The launch modes.

    public void testStandardMakesANewScreenEveryTime() {
        task("Main List");
        expect("NEW in 1", start("List", Mode.STANDARD, 0));
        expect("NEW in 1", start("Main", Mode.STANDARD, 0));
    }

    public void testSingleTopTakesTheOneOnTopAndNoOther() {
        task("Main List");
        expect("AGAIN in 1: List", start("List", Mode.SINGLE_TOP, 0));
        expect("NEW in 1", start("Main", Mode.SINGLE_TOP, 0));
    }

    public void testSingleTaskGoesBackToItsScreen() {
        task("Main List Detail");
        expect("AGAIN in 1: Main, closing Detail List", start("Main", Mode.SINGLE_TASK, 0));
        expect("NEW in 1", start("Settings", Mode.SINGLE_TASK, 0));
    }

    public void testSingleTaskWithAnAffinityOfItsOwnHasATaskOfItsOwn() {
        task("Main");
        expect("NEW in a new task", start("Player", Mode.SINGLE_TASK, "org.example.player", 0));
        task("Player Queue", "org.example.player", Mode.SINGLE_TASK);
        front(1);
        // From the other task: its own comes forward, with what is above it closed.
        expect("AGAIN in 2: Player, closing Queue",
                start("Player", Mode.SINGLE_TASK, "org.example.player", 0));
    }

    public void testSingleInstanceIsAloneInItsTask() {
        task("Main");
        expect("NEW in a new task", start("Call", Mode.SINGLE_INSTANCE, 0));
        task("Call", APP, Mode.SINGLE_INSTANCE);
        // Started again from itself, and from elsewhere.
        expect("AGAIN in 2: Call", start("Call", Mode.SINGLE_INSTANCE, 0));
        front(1);
        expect("AGAIN in 2: Call", start("Call", Mode.SINGLE_INSTANCE, 0));
    }

    public void testNothingJoinsASingleInstance() {
        task("Main");
        task("Call", APP, Mode.SINGLE_INSTANCE);
        // What it starts goes to the task of its affinity, not to its own.
        expect("NEW in 1", start("Settings", Mode.STANDARD, 0));
    }

    public void testSingleInstancePerTaskIsFoundAgain() {
        task("Editor Picker", APP, Mode.SINGLE_INSTANCE_PER_TASK);
        expect("AGAIN in 1: Editor, closing Picker", start("Editor", Mode.SINGLE_INSTANCE_PER_TASK, 0));
    }

    // The flags.

    public void testClearTopMakesAStandardScreenAfresh() {
        task("Main List Detail");
        expect("NEW in 1, closing Detail List", start("List", Mode.STANDARD, LaunchRules.CLEAR_TOP));
    }

    public void testClearTopKeepsASingleTopScreen() {
        task("Main List Detail");
        expect("AGAIN in 1: List, closing Detail", start("List", Mode.SINGLE_TOP, LaunchRules.CLEAR_TOP));
    }

    public void testClearTopWithSingleTopKeepsTheScreen() {
        task("Main List Detail");
        int flags = LaunchRules.CLEAR_TOP | LaunchRules.SINGLE_TOP;
        expect("AGAIN in 1: List, closing Detail", start("List", Mode.STANDARD, flags));
        expect("AGAIN in 1: Detail", start("Detail", Mode.STANDARD, flags));
        expect("NEW in 1", start("Settings", Mode.STANDARD, flags));
    }

    public void testClearTopTakesTheScreenNearestTheTop() {
        task("Main List Main' Detail");
        expect("NEW in 1, closing Detail Main'", start("Main", Mode.STANDARD, LaunchRules.CLEAR_TOP));
    }

    public void testNewTaskJoinsTheTaskOfItsAffinity() {
        task("Main List");
        expect("NEW in 1", start("Settings", Mode.STANDARD, LaunchRules.NEW_TASK));
        expect("NEW in a new task", start("Player", Mode.STANDARD, "other", LaunchRules.NEW_TASK));
        expect("NEW in a new task",
                start("Settings", Mode.STANDARD, LaunchRules.NEW_TASK | LaunchRules.MULTIPLE_TASK));
    }

    public void testTheIntentThatBeganATaskOnlyBringsItForward() {
        task("Main List");
        expect("AS_IT_IS in 1", start("Main", Mode.STANDARD, LaunchRules.NEW_TASK));
        // Another intent for the same activity is another screen.
        expect("NEW in 1", LaunchRules.decide(tasks, top(),
                new Request("Main", Mode.STANDARD, APP, LaunchRules.NEW_TASK, "open a file")));
    }

    public void testWithoutAnAffinityATaskIsItsFirstActivity() {
        task("Main");
        task("Share Pick", null, Mode.STANDARD);
        front(1);
        expect("AS_IT_IS in 2", start("Share", Mode.STANDARD, null, LaunchRules.NEW_TASK));
        expect("NEW in a new task", start("Pick", Mode.STANDARD, null, LaunchRules.NEW_TASK));
    }

    public void testClearTaskClosesEverything() {
        task("Main List Detail");
        int flags = LaunchRules.NEW_TASK | LaunchRules.CLEAR_TASK;
        expect("NEW in 1, closing Detail List Main", start("Login", Mode.STANDARD, flags));
        expect("NEW in 1, closing Detail List Main", start("Main", Mode.STANDARD, flags));
        expect("NEW in 1, closing Detail List Main", start("List", Mode.SINGLE_TOP, flags));
    }

    public void testClearTaskWithoutNewTaskMeansNothing() {
        task("Main List");
        expect("NEW in 1", start("Login", Mode.STANDARD, LaunchRules.CLEAR_TASK));
    }

    public void testReorderToFrontMovesTheScreenUp() {
        task("Main List Detail");
        expect("AGAIN in 1: List", start("List", Mode.STANDARD, LaunchRules.REORDER_TO_FRONT));
        expect("NEW in 1", start("Settings", Mode.STANDARD, LaunchRules.REORDER_TO_FRONT));
    }

    public void testClearTopWinsOverReorderToFront() {
        task("Main List Detail");
        expect("NEW in 1, closing Detail List",
                start("List", Mode.STANDARD, LaunchRules.CLEAR_TOP | LaunchRules.REORDER_TO_FRONT));
    }

    public void testNothingThereAtAll() {
        expect("NEW in a new task", LaunchRules.decide(tasks, null,
                new Request("Main", Mode.STANDARD, APP, 0, "Main")));
    }

    public void testFromOutsideAScreenIsANewTaskStart() {
        task("Main List");
        expect("AS_IT_IS in 1", LaunchRules.decide(tasks, null,
                new Request("Main", Mode.STANDARD, APP, 0, "Main")));
    }

    /** A task of standard screens with the app's affinity, put in front. */
    private void task(String screens) {
        task(screens, APP, Mode.STANDARD);
    }

    /** The first screen has the mode given, the others are standard. */
    private void task(String screens, String affinity, Mode root) {
        List<Screen> list = new ArrayList<>();
        for (String label : screens.split(" ")) {
            list.add(new Screen(label, list.isEmpty() ? root : Mode.STANDARD, label.replace("'", "")));
        }
        tasks.add(new Task<>(tasks.size() + 1, affinity, list));
    }

    private void front(int id) {
        Task<Screen> task = tasks.stream().filter(one -> one.id() == id).findFirst().orElseThrow();
        tasks.remove(task);
        tasks.add(task);
    }

    private Screen top() {
        return tasks.get(tasks.size() - 1).top();
    }

    private Decision<Screen> start(String name, Mode mode, int flags) {
        return start(name, mode, APP, flags);
    }

    /** From the screen on top of the front task, with an intent that names only the activity. */
    private Decision<Screen> start(String name, Mode mode, String affinity, int flags) {
        return LaunchRules.decide(tasks, top(), new Request(name, mode, affinity, flags, name));
    }

    private static void expect(String expected, Decision<Screen> decision) {
        StringBuilder said = new StringBuilder(decision.kind().name());
        said.append(decision.task() == null ? " in a new task" : " in " + decision.task().id());
        if (decision.kind() == Kind.AGAIN) {
            said.append(": ").append(decision.screen().label());
        }
        if (!decision.finish().isEmpty()) {
            said.append(", closing ").append(decision.finish().stream()
                    .map(Screen::label)
                    .collect(Collectors.joining(" ")));
        }
        assert Objects.equals(expected, said.toString()) : "expected " + expected + ", got " + said;
    }
}
