package org.kitedroid.screens;

import android.app.Activity;
import android.app.Application;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.widget.EditText;
import java.io.File;
import java.io.IOException;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.kitedroid.Runner;
import org.kitedroid.start.AppStart;
import org.kitedroid.start.Features;

/**
 * The screens of the test app (tests/apps/hello), driven as a user and the app drive them, with every step of
 * their life compared as a whole list. The main thread runs its loop, as in an app; the tests run beside it
 * and hand each action over to it. tests/runtime/test_app.py runs this.
 */
public final class ScreensTest {
    private static final String NAME = "org.kitedroid.hello";

    private static Application app;
    private static ScreenStack screens;
    private static List<String> said;
    private static List<Activity> live;

    public static void main(String[] args) throws Exception {
        AppStart start = AppStart.prepare(Features.here(false));
        app = start.bind(new File(System.getenv("KD_TEST_APK")));
        screens = start.screens();
        Class<?> events = app.getClassLoader().loadClass(NAME + ".Events");
        said = list(events, "SAID");
        live = list(events, "LIVE");
        new Thread(() -> {
            try {
                Runner.main(new String[] {args[0], ScreensTest.class.getName()});
            } catch (ReflectiveOperationException error) {
                error.printStackTrace();
                System.exit(1);
            }
        }, "tests").start();
        Looper.loop();
    }

    @SuppressWarnings("unchecked")
    private static <T> List<T> list(Class<?> holder, String field) throws ReflectiveOperationException {
        return (List<T>) holder.getField(field).get(null);
    }

    public void testTheNumbersAreAndroids() {
        equal(Intent.FLAG_ACTIVITY_NEW_TASK, LaunchRules.NEW_TASK);
        equal(Intent.FLAG_ACTIVITY_MULTIPLE_TASK, LaunchRules.MULTIPLE_TASK);
        equal(Intent.FLAG_ACTIVITY_CLEAR_TASK, LaunchRules.CLEAR_TASK);
        equal(Intent.FLAG_ACTIVITY_CLEAR_TOP, LaunchRules.CLEAR_TOP);
        equal(Intent.FLAG_ACTIVITY_SINGLE_TOP, LaunchRules.SINGLE_TOP);
        equal(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT, LaunchRules.REORDER_TO_FRONT);
        LaunchRules.Mode[] modes = LaunchRules.Mode.values();
        equal(LaunchRules.Mode.STANDARD, modes[ActivityInfo.LAUNCH_MULTIPLE]);
        equal(LaunchRules.Mode.SINGLE_TOP, modes[ActivityInfo.LAUNCH_SINGLE_TOP]);
        equal(LaunchRules.Mode.SINGLE_TASK, modes[ActivityInfo.LAUNCH_SINGLE_TASK]);
        equal(LaunchRules.Mode.SINGLE_INSTANCE, modes[ActivityInfo.LAUNCH_SINGLE_INSTANCE]);
        equal(LaunchRules.Mode.SINGLE_INSTANCE_PER_TASK,
                modes[ActivityInfo.LAUNCH_SINGLE_INSTANCE_PER_TASK]);
    }

    public void testTheAppsIconOpensItsScreen() throws IOException {
        closeAll();
        said(() -> screens.open(), "Main.create", "Main.start", "Main.resume");
        // Its window is there, with nothing to draw on: no thread of Android's graphics may be at work.
        try (DirectoryStream<Path> tasks = Files.newDirectoryStream(Path.of("/proc/self/task"))) {
            for (Path task : tasks) {
                String thread = Files.readString(task.resolve("comm")).strip();
                assert !thread.equals("RenderThread") : "a render thread is at work";
            }
        }
    }

    public void testASecondScreenAndItsAnswer() {
        Activity first = opened();
        said(() -> first.startActivityForResult(second(), 7),
                "Main.pause", "Second.create", "Second.start", "Second.resume", "Main.stop", "Main.save");
        Activity other = screen("Second");
        on(() -> {
            equal(new ComponentName(NAME, NAME + ".MainActivity"), other.getCallingActivity());
            equal(first.getTaskId(), other.getTaskId());
            equal(true, first.isTaskRoot());
            equal(false, other.isTaskRoot());
        });
        said(() -> {
            other.setResult(Activity.RESULT_OK, new Intent().putExtra("answer", "yes"));
            other.finish();
        }, "Second.pause", "Main.restart", "Main.start", "Main.result(7,-1,yes)", "Main.resume",
                "Second.stop", "Second.destroy");
    }

    /** It is never started, and what is under it is never stopped. */
    public void testAScreenThatClosesInsideOnCreate() {
        Activity first = opened();
        said(() -> first.startActivityForResult(second().putExtra("finishAtOnce", true), 3),
                "Main.pause", "Second.create", "Main.result(3,0,null)", "Main.resume", "Second.destroy");
    }

    public void testAScreenThatOnlyPassesOn() {
        Activity first = opened();
        said(() -> first.startActivity(named("Resizing").putExtra("passOn", true)),
                "Main.pause", "Resizing.create", "Second.create", "Second.start", "Second.resume",
                "Main.stop", "Main.save", "Resizing.destroy");
    }

    public void testTurningMakesTheScreenAnewWithWhatWasWritten() {
        Activity first = opened();
        on(() -> field(first).setText("kept"));
        boolean wide = landscape(first);
        said(this::turn, "Main.pause", "Main.stop", "Main.save", "Main.destroy", "Main.create(saved)",
                "Main.start", "Main.restore", "Main.resume");
        Activity anew = screen("Main");
        on(() -> {
            assert anew != first;
            equal(!wide, landscape(anew));
            equal(!wide, landscape(app.getResources().getConfiguration()));
            equal("kept", field(anew).getText().toString());
        });
        on(this::turn);
    }

    public void testAScreenThatTakesAChangeOfSizeItself() {
        Activity first = opened();
        on(() -> first.startActivity(named("Resizing")));
        Activity resizing = screen("Resizing");
        said(this::turn, "Resizing.configuration");
        // What is under it learns of the change when it is shown again.
        said(resizing::finish, "Resizing.pause", "Main.destroy", "Main.create(saved)", "Main.start",
                "Main.restore", "Main.resume", "Resizing.stop", "Resizing.destroy");
        on(this::turn);
    }

    public void testTheSameSizeAgainChangesNothing() {
        Activity first = opened();
        said(() -> {
            Rect now = first.getResources().getConfiguration().windowConfiguration.getBounds();
            screens.resize(now.width(), now.height());
        });
    }

    public void testTurnedAndTurnedBackAtOnce() {
        Activity first = opened();
        boolean wide = landscape(first);
        on(() -> {
            Rect now = first.getResources().getConfiguration().windowConfiguration.getBounds();
            screens.resize(now.height(), now.width());
            screens.resize(now.width(), now.height());
        });
        Activity last = screen("Main");
        on(() -> {
            equal(wide, landscape(last));
            equal(wide, landscape(app.getResources().getConfiguration()));
        });
    }

    public void testRecreate() {
        Activity first = opened();
        said(first::recreate, "Main.pause", "Main.stop", "Main.save", "Main.destroy", "Main.create(saved)",
                "Main.start", "Main.restore", "Main.resume");
    }

    public void testTheSameScreenOnTopIsToldTheNewIntent() {
        Activity first = opened();
        said(() -> first.startActivity(named("Main").addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)),
                "Main.pause", "Main.newIntent", "Main.resume");
    }

    public void testGoingBackToAScreenBelow() {
        Activity first = opened();
        on(() -> first.startActivity(second()));
        Activity other = screen("Second");
        said(() -> other.startActivity(named("Main")
                        .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP)),
                "Second.pause", "Main.restart", "Main.start", "Main.newIntent", "Main.resume",
                "Second.stop", "Second.destroy");
    }

    public void testFinishAffinityWithTwoScreens() {
        Activity first = opened();
        on(() -> first.startActivity(second()));
        Activity other = screen("Second");
        said(other::finishAffinity, "Second.pause", "Second.stop", "Second.destroy", "Main.destroy");
    }

    /** T13: it closes what there is when it is called, not what is opened right after. */
    public void testWhatIsOpenedAfterFinishAffinityStays() {
        Activity first = opened();
        on(() -> first.startActivity(second()));
        Activity other = screen("Second");
        said(() -> {
            other.finishAffinity();
            other.startActivity(named("Main"));
        }, "Second.pause", "Main.create", "Main.start", "Main.resume", "Second.stop", "Second.destroy",
                "Main.destroy");
    }

    public void testOnlyTheFirstScreenOfATaskRemovesItWhole() {
        Activity first = opened();
        on(() -> first.startActivity(second()));
        Activity other = screen("Second");
        said(other::finishAndRemoveTask, "Second.pause", "Main.restart", "Main.start", "Main.resume",
                "Second.stop", "Second.destroy");
        on(() -> first.startActivity(second()));
        said(first::finishAndRemoveTask, "Second.pause", "Second.stop", "Second.destroy", "Main.destroy");
    }

    public void testAScreenClosesWhatItStarted() {
        Activity first = opened();
        on(() -> first.startActivityForResult(second(), 5));
        said(() -> first.finishActivity(5), "Second.pause", "Main.restart", "Main.start",
                "Main.result(5,0,null)", "Main.resume", "Second.stop", "Second.destroy");
    }

    public void testUpToAScreenBelow() {
        Activity first = opened();
        on(() -> first.startActivity(second()));
        Activity between = screen("Second");
        on(() -> between.startActivity(named("Resizing")));
        Activity last = screen("Resizing");
        said(() -> last.navigateUpTo(named("Main").addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP)),
                "Resizing.pause", "Main.restart", "Main.start", "Main.newIntent", "Main.resume",
                "Resizing.stop", "Resizing.destroy", "Second.destroy");
    }

    public void testTheTaskGoesToTheBackAndComesAgain() {
        Activity first = opened();
        said(() -> equal(true, first.moveTaskToBack(true)), "Main.pause", "Main.stop", "Main.save");
        said(() -> screens.open(), "Main.restart", "Main.start", "Main.resume");
    }

    public void testSeveralStartedAtOnce() {
        Activity first = opened();
        said(() -> first.startActivities(new Intent[] {second(), named("Resizing")}),
                "Main.pause", "Resizing.create", "Resizing.start", "Resizing.resume", "Main.stop",
                "Main.save");
        // The one between is only made once it is to be seen.
        said(screen("Resizing")::finish, "Resizing.pause", "Second.create", "Second.start", "Second.resume",
                "Resizing.stop", "Resizing.destroy");
    }

    public void testASeeThroughScreenLeavesTheOneUnderItPaused() {
        Activity first = opened();
        said(() -> first.startActivity(named("Through")),
                "Main.pause", "Through.create", "Through.start", "Through.resume");
        Activity through = screen("Through");
        said(through::finish, "Through.pause", "Main.resume", "Through.stop", "Through.destroy");
    }

    public void testWhatAStoppedScreenSavedGoesThroughAParcel() {
        Activity first = opened();
        on(() -> first.startActivity(second().putExtra("marked", true)));
        Activity other = screen("Second");
        said(() -> other.startActivity(named("Resizing")), "Second.pause", "Resizing.create",
                "Resizing.start", "Resizing.resume", "Second.stop", "Second.save", "Second.parcelled");
    }

    /** Nobody can be asked yet: what the app holds is granted, the rest refused, and no window opens. */
    public void testAskingForAPermissionIsAnsweredAtOnce() {
        Activity first = opened();
        String[] asked = {"android.permission.INTERNET", "android.permission.CAMERA"};
        said(() -> first.requestPermissions(asked, 9),
                "Main.pause", "Main.permissions(9,[0, -1])", "Main.resume");
        // Asked while the screen is being made, the answer comes once it is there.
        said(() -> first.startActivity(second().putExtra("askAtOnce", true)),
                "Main.pause", "Second.create", "Second.start", "Second.resume", "Second.pause",
                "Second.permissions(5,[0, -1])", "Second.resume", "Main.stop", "Main.save");
    }

    public void testAnIntentWithoutAClassFindsTheAppsOwnScreen() {
        Activity first = opened();
        found(first, new Intent(NAME + ".SECOND").setPackage(NAME));
        found(first, new Intent(Intent.ACTION_VIEW, Uri.parse("note:one")).setPackage(NAME));
        found(first, new Intent(Intent.ACTION_SEND).setType("text/plain").setPackage(NAME));
    }

    public void testAndNothingElse() {
        Activity first = opened();
        // No screen of the app's takes this type, this scheme, or without the category DEFAULT this action.
        refused(first, new Intent(Intent.ACTION_SEND).setType("image/png").setPackage(NAME));
        refused(first, new Intent(Intent.ACTION_VIEW, Uri.parse("https://example.org")));
        refused(first, new Intent(Intent.ACTION_MAIN).setPackage(NAME));
        // As on a phone since Android 14: who does not say the package reaches exported screens alone.
        refused(first, new Intent(NAME + ".SECOND"));
        // Outside the app there is nothing yet (M4.5), and no such class in it.
        refused(first, new Intent().setClassName("org.example.other", "org.example.other.Screen"));
        refused(first, new Intent().setClassName(NAME, NAME + ".NoSuchActivity"));
    }

    public void testTheAppIsToldWhenItsLastScreenIsGone() {
        Activity first = opened();
        CountDownLatch gone = new CountDownLatch(1);
        screens.whenLastClosed(gone::countDown);
        on(first::finish);
        try {
            assert gone.await(5, TimeUnit.SECONDS) : "not told";
        } catch (InterruptedException error) {
            throw new IllegalStateException(error);
        }
        screens.whenLastClosed(() -> {});
    }

    public void testOrientationAskedFor() {
        Activity first = opened();
        on(() -> {
            equal(ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED, first.getRequestedOrientation());
            first.setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
            equal(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT, first.getRequestedOrientation());
        });
    }

    /* What the tests are made of. */

    private static Intent named(String screen) {
        return new Intent().setClassName(NAME, NAME + "." + screen + "Activity");
    }

    private static Intent second() {
        return named("Second");
    }

    /** Runs it on the main thread, and waits until the screens have followed. */
    private static void on(Runnable action) {
        // Waiting on the main thread for the main thread would never end.
        assert !Looper.getMainLooper().isCurrentThread() : "on() inside on()";
        CountDownLatch done = new CountDownLatch(1);
        Throwable[] failed = new Throwable[1];
        new Handler(Looper.getMainLooper()).post(() -> {
            try {
                action.run();
            } catch (RuntimeException | AssertionError error) {
                failed[0] = error;
            }
            Looper.myQueue().addIdleHandler(() -> {
                done.countDown();
                return false;
            });
        });
        try {
            assert done.await(10, TimeUnit.SECONDS) : "the main thread did not come to rest";
        } catch (InterruptedException error) {
            throw new IllegalStateException(error);
        }
        if (failed[0] instanceof RuntimeException error) {
            throw error;
        }
        if (failed[0] instanceof AssertionError error) {
            throw error;
        }
    }

    /** The action leads to exactly these steps. */
    private static void said(Runnable action, String... steps) {
        on(said::clear);
        on(action);
        List<String> seen = new ArrayList<>();
        on(() -> seen.addAll(said));
        equal(List.of(steps), seen);
    }

    /** A screen under another may only be made once that one is gone, so this takes several rounds. */
    private static void closeAll() {
        for (int round = 0; round < 5; round++) {
            on(() -> List.copyOf(live).forEach(Activity::finishAndRemoveTask));
        }
        on(() -> equal(List.of(), List.copyOf(live)));
    }

    /** Nothing but the first screen, freshly made. */
    private static Activity opened() {
        closeAll();
        on(() -> screens.open());
        return screen("Main");
    }

    private static Activity screen(String name) {
        Activity[] found = new Activity[1];
        on(() -> found[0] = live.stream()
                .filter(activity -> activity.getClass().getSimpleName().equals(name + "Activity"))
                .reduce((older, newer) -> newer)
                .orElseThrow(() -> new AssertionError("no " + name + " in " + live)));
        return found[0];
    }

    private static void found(Activity from, Intent intent) {
        said(() -> from.startActivity(intent),
                "Main.pause", "Second.create", "Second.start", "Second.resume", "Main.stop", "Main.save");
        said(screen("Second")::finish, "Second.pause", "Main.restart", "Main.start", "Main.resume",
                "Second.stop", "Second.destroy");
    }

    private static void refused(Activity from, Intent intent) {
        said(() -> {
            try {
                from.startActivity(intent);
                throw new AssertionError("started: " + intent);
            } catch (ActivityNotFoundException expected) {
                // What a phone says.
            }
        });
    }

    private static EditText field(Activity activity) {
        int id = activity.getResources().getIdentifier("field", "id", NAME);
        return activity.findViewById(id);
    }

    private static boolean landscape(Activity activity) {
        return landscape(activity.getResources().getConfiguration());
    }

    private static boolean landscape(Configuration configuration) {
        return configuration.orientation == Configuration.ORIENTATION_LANDSCAPE;
    }

    private void turn() {
        Rect now = app.getResources().getConfiguration().windowConfiguration.getBounds();
        screens.resize(now.height(), now.width());
    }

    private static void equal(Object expected, Object seen) {
        assert expected.equals(seen) : "expected " + expected + ", got " + seen;
    }
}
