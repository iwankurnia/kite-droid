package org.kitedroid;

import java.io.IOException;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/**
 * Looks up every line of build/api.txt (tools/api_check.py) in the classes that are running, and every member
 * that our code asks {@link Hidden} for, and prints those that are not there. Test code: it is never part of
 * kite-droid.jar.
 *
 * <p>Run as {@code ApiCheck api.txt classes.txt}.
 *
 * <p>This is reflection on purpose: it asks what exists, it does not use it.
 */
public final class ApiCheck {
    private ApiCheck() {}

    public static void main(String[] args) throws IOException {
        List<String> lines = Files.readAllLines(Path.of(args[0]));
        List<String> ours = Files.readAllLines(Path.of(args[1]));
        ClassLoader loader = ApiCheck.class.getClassLoader();
        List<String> missing = missing(lines, loader);
        List<String> hidden = hidden(ours, loader);
        for (String line : missing) {
            System.out.println("missing: " + line);
        }
        for (String problem : hidden) {
            System.out.println("missing: " + problem);
        }
        System.out.println((lines.size() - missing.size()) + " there, " + missing.size() + " missing");
        System.out.println(Hidden.count() + " hidden members asked for, " + hidden.size() + " problems");
        System.exit(missing.isEmpty() && hidden.isEmpty() ? 0 : 1);
    }

    /**
     * What is wrong with our handles. A handle is made, and registers, when its class is set up: so every
     * class of ours is set up first, from the list that tools/api_check.py writes of all that were compiled
     * (build/classes.txt). A class that nothing has used yet is checked too. This runs our static
     * initialisers, which therefore only make handles and constants and start nothing.
     */
    static List<String> hidden(List<String> classes, ClassLoader loader) {
        List<String> problems = new ArrayList<>();
        if (classes.isEmpty()) {
            problems.add("no classes of ours are listed, so no handle was checked");
        }
        for (String name : classes) {
            try {
                Class.forName(name.replace('/', '.'), true, loader);
            } catch (ClassNotFoundException | LinkageError error) {
                // The computer's own Java has none of our libraries; the check inside Android has them.
                boolean outside = System.getenv("KD_NATIVE") == null;
                if (!outside || !(error + " " + error.getCause()).contains("UnsatisfiedLinkError")) {
                    problems.add(name + " cannot be set up (" + error + ")");
                }
            }
        }
        for (Hidden.MissingMember member : Hidden.missing()) {
            problems.add(member.getMessage());
        }
        return problems;
    }

    static List<String> missing(List<String> lines, ClassLoader loader) {
        List<String> missing = new ArrayList<>();
        for (String line : lines) {
            try {
                if (!there(line, loader)) {
                    missing.add(line);
                }
            } catch (ClassNotFoundException | LinkageError error) {
                // The class, or a class that one of its members names, is not there.
                missing.add(line + " (" + error + ")");
            }
        }
        return missing;
    }

    /** A line is a class, `class.name:(…)…` for a method or `class.name:…` for a field. */
    private static boolean there(String line, ClassLoader loader) throws ClassNotFoundException {
        int dot = line.indexOf('.');
        String owner = dot < 0 ? line : line.substring(0, dot);
        Class<?> type = Class.forName(owner.replace('/', '.'), false, loader);
        if (dot < 0) {
            return true;
        }
        int colon = line.indexOf(':', dot);
        String name = line.substring(dot + 1, colon).replace("\"", "");
        String descriptor = line.substring(colon + 1);
        if (name.equals("<init>")) {
            for (Constructor<?> constructor : type.getDeclaredConstructors()) {
                if (descriptor(constructor.getParameterTypes(), void.class).equals(descriptor)) {
                    return true;
                }
            }
            return false;
        }
        return descriptor.startsWith("(")
                ? hasMethod(type, name, descriptor)
                : hasField(type, name, descriptor);
    }

    /** As the virtual machine resolves it: the class, what it extends, and what either implements. */
    private static boolean hasMethod(Class<?> type, String name, String descriptor) {
        if (type == null) {
            return false;
        }
        for (Method method : type.getDeclaredMethods()) {
            if (method.getName().equals(name)
                    && descriptor(method.getParameterTypes(), method.getReturnType()).equals(descriptor)) {
                return true;
            }
        }
        for (Class<?> implemented : type.getInterfaces()) {
            if (hasMethod(implemented, name, descriptor)) {
                return true;
            }
        }
        return hasMethod(type.getSuperclass(), name, descriptor);
    }

    private static boolean hasField(Class<?> type, String name, String descriptor) {
        if (type == null) {
            return false;
        }
        for (Field field : type.getDeclaredFields()) {
            if (field.getName().equals(name) && field.getType().descriptorString().equals(descriptor)) {
                return true;
            }
        }
        for (Class<?> implemented : type.getInterfaces()) {
            if (hasField(implemented, name, descriptor)) {
                return true;
            }
        }
        return hasField(type.getSuperclass(), name, descriptor);
    }

    private static String descriptor(Class<?>[] parameters, Class<?> result) {
        StringBuilder text = new StringBuilder("(");
        for (Class<?> parameter : parameters) {
            text.append(parameter.descriptorString());
        }
        return text.append(')').append(result.descriptorString()).toString();
    }
}
