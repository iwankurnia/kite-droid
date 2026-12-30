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
 * <p>A class that Java source cannot name ({@code ActivityThread$AppBindData}) is asked for by its name,
 * with {@link #type}; fields, methods and constructors of it are then asked for on that handle.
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
    /** How the message ends for a member of a class that was asked for by name and is not there. */
    private static final String NO_CLASS = "; its class is not there";

    /** Every handle made so far; classes may be set up on any thread. */
    private static final List<Handle> HANDLES = new CopyOnWriteArrayList<>();

    private Hidden() {}

    /** A field of this class or of one it extends, private too. {@code V} is what the caller holds it as. */
    public static <T, V> Field<T, V> field(Class<T> owner, String name) {
        return new Field<>(owner, owner.getName(), name);
    }

    /** A method of this class, of one it extends, or an interface's default; chosen by its parameters. */
    public static <T, R> Method<T, R> method(Class<T> owner, String name, Class<?>... parameters) {
        return new Method<>(owner, owner.getName(), name, parameters.clone());
    }

    /** A class by the name the runtime gives it: {@code android.app.ActivityThread$AppBindData}. */
    public static Type type(String name) {
        return new Type(name);
    }

    /** A field of a class found by name. */
    public static <V> Field<Object, V> field(Type owner, String name) {
        return new Field<>(owner.typeOrNull(), owner.name, name);
    }

    /** A method of a class found by name. */
    public static <R> Method<Object, R> method(Type owner, String name, Class<?>... parameters) {
        return new Method<>(owner.typeOrNull(), owner.name, name, parameters.clone());
    }

    /** A constructor of this class itself, private too; chosen by its parameters. */
    public static <T> Constructor<T> constructor(Class<T> owner, Class<?>... parameters) {
        return new Constructor<>(owner, owner.getName(), parameters.clone());
    }

    /** A constructor of a class found by name. */
    public static Constructor<Object> constructor(Type owner, Class<?>... parameters) {
        return new Constructor<>(owner.typeOrNull(), owner.name, parameters.clone());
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

    /** What all handles share: whom they asked for, and what to say if it was not there. */
    public abstract static class Handle {
        /** The class asked, by name: it may be the class itself that is not there. */
        final String ownerName;
        final String name;
        /** How the message for one that is not there ends: what exists instead. Null where it was found. */
        String absent;

        private Handle(String ownerName, String name) {
            this.ownerName = Objects.requireNonNull(ownerName);
            this.name = Objects.requireNonNull(name);
        }

        /** A new one each time, so that its trace shows where the handle was used. */
        final MissingMember problem() {
            return new MissingMember(description(), absent);
        }

        abstract String description();

        /** "; there is: ..." or, where nothing is like it, what that says about the class. */
        final String noted(List<String> existing) {
            if (!existing.isEmpty()) {
                return "; there is: " + String.join(", ", existing);
            }
            return "; " + ownerName.substring(ownerName.lastIndexOf('.') + 1) + " has nothing like it";
        }
    }

    /** A class that was looked up once by its name. */
    public static final class Type extends Handle {
        private final Class<?> found;

        private Type(String name) {
            super(name, name);
            found = find(name);
            if (found == null) {
                List<String> others = instead(name);
                absent = others.isEmpty() ? "" : noted(others);
            }
            HANDLES.add(this);
        }

        /** The class; use it where Java asks for one, as a parameter's type for instance. */
        @SuppressWarnings("unchecked")
        public Class<Object> get() {
            if (found == null) {
                throw problem();
            }
            return (Class<Object>) found;
        }

        private Class<?> typeOrNull() {
            return found;
        }

        @Override
        String description() {
            return "class " + name;
        }

        /** Not set up by this: that is left to the first use of what is in it. */
        private static Class<?> find(String name) {
            try {
                return Class.forName(name, false, Hidden.class.getClassLoader());
            } catch (ClassNotFoundException | LinkageError error) {
                return null;
            }
        }

        /** Where the class was nested in another: what that one holds now. */
        private static List<String> instead(String name) {
            int nested = name.lastIndexOf('$');
            Class<?> outer = nested < 0 ? null : find(name.substring(0, nested));
            if (outer == null) {
                return List.of();
            }
            return first(Stream.of(outer.getDeclaredClasses()).map(Class::getName));
        }
    }

    /** A field that was looked up once. */
    public static final class Field<T, V> extends Handle {
        private final java.lang.reflect.Field found;

        /** {@code owner} is null where a class asked for by name is not there. */
        private Field(Class<?> owner, String ownerName, String name) {
            super(ownerName, name);
            found = owner == null ? null : find(owner, name);
            if (found == null) {
                absent = owner == null ? NO_CLASS : noted(instead(owner, name));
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
            return "field " + ownerName + "." + name;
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

        /** {@code owner} is null where a class asked for by name is not there. */
        private Method(Class<?> owner, String ownerName, String name, Class<?>[] parameters) {
            super(ownerName, name);
            this.parameters = parameters;
            found = owner == null ? null : find(owner, name, parameters);
            if (found == null) {
                absent = owner == null ? NO_CLASS : noted(instead(owner, name, parameters));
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
            return "method " + ownerName + "." + name + list(parameters);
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

    /** A constructor that was looked up once. */
    public static final class Constructor<T> extends Handle {
        private final Class<?>[] parameters;
        private final java.lang.reflect.Constructor<?> found;

        /** {@code owner} is null where a class asked for by name is not there. */
        private Constructor(Class<?> owner, String ownerName, Class<?>[] parameters) {
            super(ownerName, "<init>");
            this.parameters = parameters;
            found = owner == null ? null : find(owner, parameters);
            if (found == null) {
                absent = owner == null ? NO_CLASS : noted(instead(owner));
            }
            HANDLES.add(this);
        }

        /** Makes one. What the constructor throws comes through as it was thrown, as for a method. */
        @SuppressWarnings("unchecked")
        public T call(Object... arguments) {
            if (found == null) {
                throw problem();
            }
            try {
                return (T) found.newInstance(arguments);
            } catch (InvocationTargetException error) {
                throw Hidden.<RuntimeException>unchanged(error.getCause());
            } catch (IllegalAccessException | InstantiationException error) {
                throw new IllegalStateException("cannot call " + found, error);
            }
        }

        @Override
        String description() {
            return "constructor " + ownerName + Method.list(parameters);
        }

        private static java.lang.reflect.Constructor<?> find(Class<?> owner, Class<?>[] parameters) {
            try {
                java.lang.reflect.Constructor<?> constructor = owner.getDeclaredConstructor(parameters);
                constructor.setAccessible(true);
                return constructor;
            } catch (NoSuchMethodException | LinkageError error) {
                return null;
            }
        }

        private static List<String> instead(Class<?> owner) {
            return first(Stream.of(owner.getDeclaredConstructors())
                    .map(found -> owner.getSimpleName() + Method.list(found.getParameterTypes())));
        }
    }

    /** A member asked for by name is not in the Android that is running. */
    public static final class MissingMember extends RuntimeException {
        private static final long serialVersionUID = 1;

        private MissingMember(String wanted, String ending) {
            super("there is no " + wanted + ending);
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
