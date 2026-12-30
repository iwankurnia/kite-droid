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
 * Looks up every line of build/api.txt (tools/api_check.py) in the classes that are running, and prints those
 * that are not there. Test code: it is never part of kite-droid.jar.
 *
 * <p>This is reflection on purpose: it asks what exists, it does not use it.
 */
public final class ApiCheck {
    private ApiCheck() {}

    public static void main(String[] args) throws IOException {
        List<String> lines = Files.readAllLines(Path.of(args[0]));
        List<String> missing = missing(lines, ApiCheck.class.getClassLoader());
        for (String line : missing) {
            System.out.println("missing: " + line);
        }
        System.out.println((lines.size() - missing.size()) + " there, " + missing.size() + " missing");
        System.exit(missing.isEmpty() ? 0 : 1);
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
