package org.kitedroid.screens;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Objects;

/**
 * Where an activity that is being started goes: Android's rules for flags, launch modes and task
 * affinities, as "Tasks and back stack" and {@code ActivityStarter} have them. It decides and changes
 * nothing, and needs nothing of Android's, so it is tested on any Java.
 *
 * <p>A task is a pile of screens, the last one on top; the tasks are a pile too.
 */
public final class LaunchRules {
    /* Android's own numbers, so that an intent's flags go in as they are. AppTest holds them to Intent's. */
    public static final int NEW_TASK = 0x10000000;
    public static final int MULTIPLE_TASK = 0x08000000;
    public static final int CLEAR_TASK = 0x00008000;
    public static final int CLEAR_TOP = 0x04000000;
    public static final int SINGLE_TOP = 0x20000000;
    public static final int REORDER_TO_FRONT = 0x00020000;

    /** In the order of {@code ActivityInfo.LAUNCH_*}, so the ordinal is Android's number. */
    public enum Mode {
        STANDARD, SINGLE_TOP, SINGLE_TASK, SINGLE_INSTANCE, SINGLE_INSTANCE_PER_TASK;

        /** Whether such an activity is looked for before another is made. */
        boolean isSingle() {
            return this == SINGLE_TASK || this == SINGLE_INSTANCE || this == SINGLE_INSTANCE_PER_TASK;
        }
    }

    /** What the rules need to know of a screen. */
    public interface Placed {
        /** The activity's class. */
        String name();

        Mode mode();

        /** What it was started with: two equal ones ask for the same thing ({@code Intent.filterEquals}). */
        Object asked();
    }

    /** The last screen of the list is on top. */
    public record Task<S extends Placed>(int id, String affinity, List<S> screens) {
        public S root() {
            return screens.get(0);
        }

        public S top() {
            return screens.get(screens.size() - 1);
        }
    }

    /** What is being started. The affinity is null for an activity that says it has none. */
    public record Request(String name, Mode mode, String affinity, int flags, Object asked) {}

    public enum Kind {
        /** A new screen on top of the task, or as the first of a new one. */
        NEW,
        /** A screen that is there goes on top and is given the intent ({@code onNewIntent}). */
        AGAIN,
        /** The task comes to the front as it is. */
        AS_IT_IS
    }

    /**
     * What is to be done. The screens of {@code finish} are closed first, in that order. A null task means a
     * new one. {@code screen} is the one that is used again, for {@link Kind#AGAIN} alone.
     */
    public record Decision<S extends Placed>(Kind kind, Task<S> task, List<S> finish, S screen) {}

    private LaunchRules() {}

    /**
     * @param tasks the tasks as they are, the front one last; screens that are closing are not in them
     * @param source the screen that asks, or null when nothing on the screen does
     */
    public static <S extends Placed> Decision<S> decide(List<Task<S>> tasks, S source, Request request) {
        Task<S> own = taskOf(tasks, source);
        // Nothing else joins an activity that is alone in its task.
        boolean newTask = has(request, NEW_TASK) || request.mode().isSingle() || own == null
                || own.root().mode() == Mode.SINGLE_INSTANCE;
        Task<S> task = own;
        S found = null;
        if (newTask) {
            found = request.mode().isSingle() ? instance(tasks, request.name()) : null;
            task = found != null ? taskOf(tasks, found) : taskFor(tasks, request);
        }
        if (task == null) {
            return new Decision<>(Kind.NEW, null, List.of(), null);
        }
        // Without NEW_TASK the flag means nothing.
        if (has(request, NEW_TASK) && has(request, CLEAR_TASK)) {
            return new Decision<>(Kind.NEW, task, fromTop(task.screens(), 0), null);
        }
        if (found != null || has(request, CLEAR_TOP)) {
            S there = found != null ? found : instance(List.of(task), request.name());
            if (there != null) {
                return backTo(task, there, request);
            }
        }
        S top = task.top();
        boolean onTop = top.name().equals(request.name());
        if (onTop && (has(request, SINGLE_TOP) || request.mode() != Mode.STANDARD)) {
            return new Decision<>(Kind.AGAIN, task, List.of(), top);
        }
        if (has(request, REORDER_TO_FRONT) && !has(request, CLEAR_TOP)) {
            S there = instance(List.of(task), request.name());
            if (there != null) {
                return new Decision<>(Kind.AGAIN, task, List.of(), there);
            }
        }
        // The launcher's way back into an app: the intent that began the task changes nothing in it.
        if (newTask && !has(request, MULTIPLE_TASK) && task.root().name().equals(request.name())
                && Objects.equals(task.root().asked(), request.asked())) {
            return new Decision<>(Kind.AS_IT_IS, task, List.of(), null);
        }
        return new Decision<>(Kind.NEW, task, List.of(), null);
    }

    /**
     * Everything above the screen closes. It takes the intent itself, except that a standard activity that
     * was not also asked for with SINGLE_TOP is made afresh.
     */
    private static <S extends Placed> Decision<S> backTo(Task<S> task, S there, Request request) {
        int at = task.screens().indexOf(there);
        if (request.mode() == Mode.STANDARD && !has(request, SINGLE_TOP)) {
            return new Decision<>(Kind.NEW, task, fromTop(task.screens(), at), null);
        }
        return new Decision<>(Kind.AGAIN, task, fromTop(task.screens(), at + 1), there);
    }

    /** The task that a new-task start joins, or null for a new one. */
    private static <S extends Placed> Task<S> taskFor(List<Task<S>> tasks, Request request) {
        boolean plain = !request.mode().isSingle();
        if (request.mode() == Mode.SINGLE_INSTANCE || plain && has(request, MULTIPLE_TASK)) {
            return null;
        }
        for (int i = tasks.size() - 1; i >= 0; i--) {
            Task<S> task = tasks.get(i);
            boolean same = request.affinity() != null
                    ? request.affinity().equals(task.affinity())
                    : task.root().name().equals(request.name());
            if (same && task.root().mode() != Mode.SINGLE_INSTANCE) {
                return task;
            }
        }
        return null;
    }

    private static <S extends Placed> Task<S> taskOf(List<Task<S>> tasks, S screen) {
        return tasks.stream().filter(task -> task.screens().contains(screen)).findFirst().orElse(null);
    }

    /** The one of that activity nearest the front, or null. */
    private static <S extends Placed> S instance(List<Task<S>> tasks, String name) {
        for (int i = tasks.size() - 1; i >= 0; i--) {
            List<S> screens = tasks.get(i).screens();
            for (int j = screens.size() - 1; j >= 0; j--) {
                if (screens.get(j).name().equals(name)) {
                    return screens.get(j);
                }
            }
        }
        return null;
    }

    /** The screens from the top down to the one at {@code last}. */
    private static <S extends Placed> List<S> fromTop(List<S> screens, int last) {
        List<S> found = new ArrayList<>(screens.subList(last, screens.size()));
        Collections.reverse(found);
        return found;
    }

    private static boolean has(Request request, int flag) {
        return (request.flags() & flag) != 0;
    }
}
