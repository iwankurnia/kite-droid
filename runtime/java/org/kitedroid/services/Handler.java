package org.kitedroid.services;

import android.os.IInterface;
import android.os.RemoteException;
import android.util.Log;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;
import java.util.stream.Stream;

/**
 * Answers some methods of one of Android's interfaces.
 *
 * <p>A subclass is a normal class: each of its methods that is not private or static answers the interface's
 * method of the same name. It takes the same parameters, or only the first of them where the interface has no
 * second method of that name. A method that fits none of the interface's stops the start: after a change in
 * Android it would otherwise be passed over in silence. So helpers are private.
 */
abstract class Handler {
    private static final String TAG = "kite-droid";
    /** How many of the interface's methods a message names at most. */
    private static final int SUGGESTIONS = 4;

    private final Class<?> answered;
    /** The interface's method to ours. Written by {@link #bind} alone, before the first call. */
    private final Map<Method, Method> answers = new HashMap<>();

    protected Handler(Class<? extends IInterface> answered) {
        this.answered = answered;
    }

    final Class<?> answered() {
        return answered;
    }

    /** Finds which method of the interface each of ours answers. Only this interface is looked through. */
    final void bind() {
        Method[] offered = answered.getMethods();
        for (Class<?> type = getClass(); type != Handler.class; type = type.getSuperclass()) {
            for (Method own : type.getDeclaredMethods()) {
                int kind = own.getModifiers();
                if (Modifier.isPrivate(kind) || Modifier.isStatic(kind) || own.isSynthetic()) {
                    continue;
                }
                own.setAccessible(true);
                if (answers.put(match(own, offered), own) != null) {
                    throw wrong(own, "another method of the handler answers the same one already");
                }
            }
        }
    }

    final boolean answers(Method wanted) {
        return answers.containsKey(wanted);
    }

    /** Calls ours. What it throws reaches the caller as it would from a phone's service. */
    final Object answer(Method wanted, Object[] arguments) throws Throwable {
        Method own = answers.get(wanted);
        // The proxy gives null where there are no arguments, and then ours takes none either.
        Object[] given = arguments == null ? null : Arrays.copyOf(arguments, own.getParameterCount());
        try {
            return own.invoke(this, given);
        } catch (InvocationTargetException error) {
            Throwable thrown = error.getCause();
            Log.w(TAG, answered.getSimpleName() + "." + wanted.getName() + " failed", thrown);
            throw asOnAPhone(wanted, thrown);
        }
    }

    /** A checked exception that the method does not declare would reach the caller wrapped by the proxy. */
    private static Throwable asOnAPhone(Method wanted, Throwable thrown) {
        if (thrown instanceof RuntimeException || thrown instanceof Error
                || Stream.of(wanted.getExceptionTypes()).anyMatch(type -> type.isInstance(thrown))) {
            return thrown;
        }
        RemoteException remote = new RemoteException(thrown.toString());
        remote.initCause(thrown);
        return remote;
    }

    private Method match(Method own, Method[] offered) {
        List<Method> named = Stream.of(offered)
                .filter(method -> method.getName().equals(own.getName())
                        && !Modifier.isStatic(method.getModifiers()))
                .toList();
        if (named.isEmpty()) {
            throw wrong(own, "has no method of that name; nearest: " + list(nearest(own.getName(), offered)));
        }
        Class<?>[] ours = own.getParameterTypes();
        Method found = named.stream()
                .filter(method -> Arrays.equals(method.getParameterTypes(), ours))
                .findFirst()
                .orElse(null);
        if (found == null) {
            if (named.size() > 1) {
                throw wrong(own, "has several of that name, so all parameters must be given: " + list(named));
            }
            if (!startsWith(named.get(0).getParameterTypes(), ours)) {
                throw wrong(own, "takes other parameters: " + list(named));
            }
            found = named.get(0);
        }
        Class<?> wanted = found.getReturnType();
        boolean fits = wanted.isPrimitive()
                ? own.getReturnType() == wanted
                : wanted.isAssignableFrom(own.getReturnType());
        if (!fits) {
            throw wrong(own, "returns something else: " + wanted.getSimpleName() + " " + signature(found));
        }
        return found;
    }

    private static boolean startsWith(Class<?>[] all, Class<?>[] first) {
        return first.length <= all.length && Arrays.equals(Arrays.copyOf(all, first.length), first);
    }

    private IllegalStateException wrong(Method own, String why) {
        return new IllegalStateException(getClass().getSimpleName() + "." + signature(own) + ": "
                + answered.getSimpleName() + " " + why);
    }

    private static String list(List<Method> methods) {
        return methods.stream().map(Handler::signature).collect(Collectors.joining(", "));
    }

    private static String signature(Method method) {
        return method.getName() + Stream.of(method.getParameterTypes())
                .map(Class::getSimpleName)
                .collect(Collectors.joining(", ", "(", ")"));
    }

    /** The methods whose names differ least: a typing mistake, or a new name in a newer Android. */
    private static List<Method> nearest(String name, Method[] offered) {
        List<Method> sorted = new ArrayList<>(List.of(offered));
        sorted.sort(Comparator.<Method>comparingInt(method -> distance(name, method.getName()))
                .thenComparing(Method::getName));
        return sorted.subList(0, Math.min(SUGGESTIONS, sorted.size()));
    }

    /** How many letters must be added, dropped or changed to turn one into the other. */
    private static int distance(String one, String other) {
        int[] row = new int[other.length() + 1];
        for (int j = 0; j < row.length; j++) {
            row[j] = j;
        }
        for (int i = 1; i <= one.length(); i++) {
            int corner = row[0];
            row[0] = i;
            for (int j = 1; j < row.length; j++) {
                int above = row[j];
                int change = corner + (one.charAt(i - 1) == other.charAt(j - 1) ? 0 : 1);
                row[j] = Math.min(change, Math.min(above, row[j - 1]) + 1);
                corner = above;
            }
        }
        return row[other.length()];
    }
}
