package org.kitedroid;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.TreeSet;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.stream.Collectors;
import java.util.stream.Stream;

/**
 * The one way to members that Android does not let other code see.
 *
 * <p>Make every handle in a {@code static final} field of the class that uses it:
 *
 * <pre>
 * private static final Hidden.Field&lt;ActivityThread, Handler&gt; HANDLER =
 *         Hidden.field(ActivityThread.class, "mH");
 * </pre>
 *
 * <p>The member is looked up by name there, once; using the handle looks up nothing. A member that is not
 * there is remembered and thrown as {@link MissingMember} at the first use, not while the class is set up:
 * so one missing name does not take its class down with it, and every missing one can be listed
 * ({@link #missing}). Every handle registers itself for that. {@code ApiCheck} sets up all our classes
 * first, so that a handle in a class nothing has used yet is counted too.
 */
public final class Hidden {
    /** How many members that do exist a message names at most. */
    private static final int SUGGESTIONS = 12;

    /** Every handle made so far; classes may be set up on any thread. */
    private static final List<Handle> HANDLES = new CopyOnWriteArrayList<>();

    private Hidden() {}

    /** A field of this class or of one it extends, private too. {@code V} is what the caller holds it as. */
    public static <T, V> Field<T, V> field(Class<T> owner, String name) {
        return new Field<>(owner, name);
    }

    /** A method of this class, of one it extends, or an interface's default; chosen by its parameters. */
    public static <T, R> Method<T, R> method(Class<T> owner, String name, Class<?>... parameters) {
        return new Method<>(owner, name, parameters.clone());
    }

    /** One for every handle made so far that found nothing. */
    static List<MissingMember> missing() {
        return HANDLES.stream()
                .filter(handle -> handle.absent != null)
                .map(Handle::problem)
                .collect(Collectors.toList());
    }

    static int count() {
        return HANDLES.size();
    }

    /** What the handles of both kinds share: whom they asked for, and what to say if it was not there. */
    public abstract static class Handle {
        final Class<?> owner;
        final String name;
        /** What exists instead, or null where the member was found. */
        List<String> absent;

        private Handle(Class<?> owner, String name) {
            this.owner = Objects.requireNonNull(owner);
            this.name = Objects.requireNonNull(name);
        }

        /** A new one each time, so that its trace shows where the handle was used. */
        final MissingMember problem() {
            return new MissingMember(owner, description(), absent);
        }

        abstract String description();
    }

    /** A field that was looked up once. */
    public static final class Field<T, V> extends Handle {
        private final java.lang.reflect.Field found;

        private Field(Class<T> owner, String name) {
            super(owner, name);
            found = find(owner, name);
            if (found == null) {
                absent = instead(owner, name);
            }
            HANDLES.add(this);
        }

        /** The value; {@code object} is null for a static field. */
        @SuppressWarnings("unchecked")
        public V get(T object) {
            try {
                return (V) member().get(object);
            } catch (IllegalAccessException error) {
                throw new IllegalStateException("cannot read " + found, error);
            }
        }

        /** Writes the value; {@code object} is null for a static field. */
        public void set(T object, V value) {
            try {
                member().set(object, value);
            } catch (IllegalAccessException error) {
                throw new IllegalStateException("cannot write " + found, error);
            }
        }

        private java.lang.reflect.Field member() {
            if (found == null) {
                throw problem();
            }
            return found;
        }

        @Override
        String description() {
            return "field " + owner.getName() + "." + name;
        }

        private static java.lang.reflect.Field find(Class<?> owner, String name) {
            for (Class<?> type : family(owner)) {
                try {
                    java.lang.reflect.Field field = type.getDeclaredField(name);
                    field.setAccessible(true);
                    return field;
                } catch (NoSuchFieldException | LinkageError error) {
                    // Not in this one. A LinkageError means it names a class that is not there.
                }
            }
            return null;
        }

        /** Fields with a name like it, and methods that carry the name: where did it go? */
        private static List<String> instead(Class<?> owner, String name) {
            String stem = stem(name);
            Stream<String> fields = members(owner, Class::getDeclaredFields)
                    .filter(field -> {
                        String other = stem(field.getName());
                        return other.contains(stem) || stem.contains(other) && other.length() > 3;
                    })
                    .map(field -> field.getType().getSimpleName() + " " + field.getName());
            Stream<String> methods = members(owner, Class::getDeclaredMethods)
                    .filter(method -> method.getName().equalsIgnoreCase(name))
                    .map(Method::signature);
            return first(Stream.concat(fields, methods));
        }

        /** "mHandler" and "sHandler" are "handler". */
        private static String stem(String name) {
            return name.replaceFirst("^[ms](?=[A-Z])", "").toLowerCase(Locale.ROOT);
        }
    }

    /** A method that was looked up once. */
    public static final class Method<T, R> extends Handle {
        private final Class<?>[] parameters;
        private final java.lang.reflect.Method found;

        private Method(Class<T> owner, String name, Class<?>[] parameters) {
            super(owner, name);
            this.parameters = parameters;
            found = find(owner, name, parameters);
            if (found == null) {
                absent = instead(owner, name, parameters);
            }
            HANDLES.add(this);
        }

        /**
         * Calls it; {@code object} is null for a static method. What the method throws comes through as it
         * was thrown. The compiler cannot know which exceptions those are: catch {@code Exception} to catch a
         * checked one.
         */
        @SuppressWarnings("unchecked")
        public R call(T object, Object... arguments) {
            if (found == null) {
                throw problem();
            }
            try {
                return (R) found.invoke(object, arguments);
            } catch (InvocationTargetException error) {
                throw Hidden.<RuntimeException>unchanged(error.getCause());
            } catch (IllegalAccessException error) {
                throw new IllegalStateException("cannot call " + found, error);
            }
        }

        @Override
        String description() {
            return "method " + owner.getName() + "." + name + list(parameters);
        }

        private static java.lang.reflect.Method find(Class<?> owner, String name, Class<?>[] parameters) {
            for (Class<?> type : family(owner)) {
                try {
                    java.lang.reflect.Method method = type.getDeclaredMethod(name, parameters);
                    // An abstract one of an interface is found after the class that implements it.
                    method.setAccessible(true);
                    return method;
                } catch (NoSuchMethodException | LinkageError error) {
                    // Not in this one.
                }
            }
            return null;
        }

        /** The other forms of that name, and methods that take the same things under another name. */
        private static List<String> instead(Class<?> owner, String name, Class<?>[] parameters) {
            Stream<String> named = members(owner, Class::getDeclaredMethods)
                    .filter(method -> method.getName().equals(name))
                    .map(Method::signature);
            // Very many methods take nothing: that they match says nothing.
            Stream<String> alike = members(owner, Class::getDeclaredMethods)
                    .filter(method -> parameters.length > 0
                            && !Modifier.isVolatile(method.getModifiers())
                            && List.of(method.getParameterTypes()).equals(List.of(parameters)))
                    .map(Method::signature);
            return first(Stream.concat(named, alike));
        }

        private static String signature(java.lang.reflect.Method method) {
            return method.getName() + list(method.getParameterTypes());
        }

        private static String list(Class<?>[] parameters) {
            return Stream.of(parameters)
                    .map(Class::getTypeName)
                    .collect(Collectors.joining(", ", "(", ")"));
        }
    }

    /** A member asked for by name is not in the Android that is running. */
    public static final class MissingMember extends RuntimeException {
        private static final long serialVersionUID = 1;

        private MissingMember(Class<?> owner, String wanted, List<String> existing) {
            super("there is no " + wanted + (existing.isEmpty()
                    ? "; " + owner.getSimpleName() + " has nothing like it"
                    : "; there is: " + String.join(", ", existing)));
        }
    }

    /** The class, then what it extends, then every interface of any of them. */
    private static List<Class<?>> family(Class<?> owner) {
        List<Class<?>> types = new ArrayList<>();
        for (Class<?> type = owner; type != null; type = type.getSuperclass()) {
            types.add(type);
        }
        // The list grows while it is gone through: interfaces extend interfaces.
        for (int i = 0; i < types.size(); i++) {
            for (Class<?> implemented : types.get(i).getInterfaces()) {
                if (!types.contains(implemented)) {
                    types.add(implemented);
                }
            }
        }
        return types;
    }

    private interface Declared<M> {
        M[] of(Class<?> type);
    }

    private static <M> Stream<M> members(Class<?> owner, Declared<M> declared) {
        return family(owner).stream().flatMap(type -> {
            try {
                return Stream.of(declared.of(type));
            } catch (LinkageError error) {
                return Stream.empty();  // only for the message: what cannot be listed is left out
            }
        });
    }

    private static List<String> first(Stream<String> names) {
        return names.collect(Collectors.toCollection(TreeSet::new)).stream().limit(SUGGESTIONS).toList();
    }

    /** Throws it as it is, checked or not. */
    @SuppressWarnings("unchecked")
    private static <E extends Throwable> RuntimeException unchanged(Throwable thrown) throws E {
        throw (E) thrown;
    }
}
