#!/usr/bin/env python3
"""Makes the C table that replaces Android's native methods with calls to our Java classes.

Reads the real Android classes (the jar javac compiles against) and our compiled classes. For each pair
`android.class = org.kitedroid.OurClass` in the targets file, every native method of the Android class gets a
C function of the same JNI shape: it calls the static method of the same name and shape in our class (the
Android object or class first), or answers 0/nothing where our class has no such method. Replace.java hands
the table to RegisterNatives (runtime/native/redirect.c). The table is made at build time, not by looking at
the classes at run time.
"""

import argparse
import importlib.util
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ANDROID_JAR = ROOT / "cache/downloads/android-classes.jar"
CLASSES = ROOT / "build/classes"
TARGETS = ROOT / "runtime/java/nativecalls/targets.txt"
INTO = ROOT / "build/native/native_calls.c"

ACC_STATIC = 0x0008
ACC_NATIVE = 0x0100


def _api():
    spec = importlib.util.spec_from_file_location(
        "kd_api_check", Path(__file__).resolve().parent / "api_check.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api = _api()

JNI_TYPES = {
    "Z": "jboolean",
    "B": "jbyte",
    "C": "jchar",
    "S": "jshort",
    "I": "jint",
    "J": "jlong",
    "F": "jfloat",
    "D": "jdouble",
}
CALLS = {
    "Z": ("Boolean", "JNI_CALL_STATIC_BOOLEAN"),
    "B": ("Byte", "JNI_CALL_STATIC_BYTE"),
    "C": ("Char", "JNI_CALL_STATIC_CHAR"),
    "S": ("Short", "JNI_CALL_STATIC_SHORT"),
    "I": ("Int", "JNI_CALL_STATIC_INT"),
    "J": ("Long", "JNI_CALL_STATIC_LONG"),
    "F": ("Float", "JNI_CALL_STATIC_FLOAT"),
    "D": ("Double", "JNI_CALL_STATIC_DOUBLE"),
}


class Problem(Exception):
    """Something the person can act on."""


@dataclass
class Answer:
    """One native method of an Android class, and the method of ours that answers it, if any."""

    name: str
    descriptor: str
    static: bool
    ours: str | None  # our method's descriptor, with the receiver first


def split_descriptor(descriptor: str) -> tuple[list[str], str]:
    """The parameter types and the return type of a JVM method descriptor."""
    if not descriptor.startswith("("):
        raise ValueError(f"not a method descriptor: {descriptor}")
    end = descriptor.index(")")
    params = []
    at = 1
    while at < end:
        start = at
        while descriptor[at] == "[":
            at += 1
        if descriptor[at] == "L":
            at = descriptor.index(";", at) + 1
        else:
            at += 1
        params.append(descriptor[start:at])
    return params, descriptor[end + 1 :]


def jni_type(descriptor: str) -> str:
    if descriptor in JNI_TYPES:
        return JNI_TYPES[descriptor]
    if descriptor.startswith(("L", "[")):
        return "jobject"
    raise ValueError(f"not a value type: {descriptor}")


def read_targets(path: Path) -> list[tuple[str, str]]:
    pairs = []
    if not path.exists():
        return pairs
    for number, line in enumerate(path.read_text().splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if "=" not in line:
            raise Problem(f"{path}:{number}: expected `android.class = org.kitedroid.OurClass`")
        android, ours = (part.strip() for part in line.split("=", 1))
        if not android or not ours:
            raise Problem(f"{path}:{number}: expected `android.class = org.kitedroid.OurClass`")
        pairs.append((android, ours))
    return pairs


def read_android(jar: Path, name: str):
    entry = name.replace(".", "/") + ".class"
    with zipfile.ZipFile(jar) as classes:
        try:
            data = classes.read(entry)
        except KeyError:
            raise Problem(f"{jar} has no {entry}") from None
    # @CriticalNative methods are called with the raw C ABI (no JNIEnv, no receiver), so a JNI function of
    # the native method's shape cannot answer them. Refuse the class rather than crash at run time.
    if b"CriticalNative" in data:
        raise Problem(f"{name} has a @CriticalNative method; the JNI table cannot answer it")
    return api.parse(data)


def read_ours(folder: Path) -> dict[str, object]:
    found = {}
    if not folder.is_dir():
        return found
    for path in sorted(folder.rglob("*.class")):
        parsed = api.parse(path.read_bytes())
        found[parsed.name] = parsed
    return found


def _answer(android_name: str, ours, name: str, descriptor: str, same_shape: bool) -> str | None:
    params, result = split_descriptor(descriptor)
    candidates = []
    for order, (method, method_descriptor, access) in enumerate(ours.methods):
        if method != name or not access & ACC_STATIC or access & ACC_NATIVE:
            continue
        our_params, our_result = split_descriptor(method_descriptor)
        if len(our_params) < 1 or not our_params[0].startswith(("L", "[")):
            continue
        if same_shape and (
            len(our_params) != len(params) + 1 or our_params[1:] != params or our_result != result
        ):
            continue
        first = our_params[0]
        # Prefer Object, then Class, then the Android class itself, over any other reference type.
        rank = 0 if first == "Ljava/lang/Object;" else 1 if first == "Ljava/lang/Class;" else 2
        if first == "L" + android_name.replace(".", "/") + ";":
            rank = 1
        candidates.append((rank, order, method_descriptor))
    if not candidates:
        return None
    return min(candidates)[2]


def answer_for(android_name: str, ours, name: str, descriptor: str) -> str | None:
    """Our static method of that name and shape, with the Android object or class first, if there is one.

    When our class has one of that name in another shape, it answers the method the image has and the jar
    does not (T73): the table registers our shape, and the image keeps the one it does not have.
    """
    exact = _answer(android_name, ours, name, descriptor, True)
    if exact is not None:
        return exact
    other = _answer(android_name, ours, name, descriptor, False)
    if other is not None:
        # Said aloud: a type of ours that is merely wrong leaves Android's own method in place, silently
        # (T192). This is right only where the image's method differs from the jar's.
        print(f"native calls: {android_name}.{name} is answered in another shape than the jar's")
    return other


def wrapper(index: int, method: int, answer: Answer) -> list[str]:
    """The C function of the native method's JNI shape."""
    params, result = split_descriptor(answer.descriptor)
    self_type = "jclass" if answer.static else "jobject"
    arguments = ["kd_jni env", f"{self_type} self"]
    for number, param in enumerate(params):
        arguments.append(f"{jni_type(param)} a{number}")
    returned = "void" if result == "V" else jni_type(result)
    name = f"answer_{index}_{method}"
    lines = [f"static {returned} {name}({', '.join(arguments)}) {{"]
    if answer.ours is None:
        for argument in arguments:
            lines.append(f"    (void){argument.split()[-1]};")
        if result != "V":
            lines.append("    return (jobject)0;" if result.startswith(("L", "[")) else "    return 0;")
        lines.append("}")
        return lines
    call = (
        CALLS.get(result, ("Object", "JNI_CALL_STATIC_OBJECT"))[1]
        if result != "V"
        else "JNI_CALL_STATIC_VOID"
    )
    passed = ["env", f"answers_{index}", f"method_{index}_{method}", "self"]
    passed += [f"a{number}" for number in range(len(params))]
    invoke = f"KD_JNI(env, {call}, {returned}, jclass, jmethodID, ...)({', '.join(passed)})"
    lines.append(f"    return {invoke};" if result != "V" else f"    {invoke};")
    lines.append("}")
    return lines


def make(
    android_jar: Path = ANDROID_JAR, classes: Path = CLASSES, targets: Path = TARGETS, into: Path = INTO
):
    """Writes the C table. Returns (classes, native methods, answered methods)."""
    pairs = read_targets(targets)
    ours = read_ours(classes)
    lines = [
        "// Made by tools/native_calls.py from Android's real classes and our classes. Do not edit.",
        "// The table Replace.java hands to RegisterNatives (docs/redirect.md).",
        '#include "redirect.h"',
        '#include "jni.h"',
        '#include "bionic.h"',
        "",
    ]
    entries = []
    total_methods = 0
    total_answered = 0
    for index, (android_name, our_name) in enumerate(pairs):
        our = ours.get(our_name.replace(".", "/"))
        if our is None:
            raise Problem(f"{our_name} is not among the classes in {classes}: compile our Java first")
        android = read_android(android_jar, android_name)
        natives = [
            (name, descriptor, bool(access & ACC_STATIC))
            for name, descriptor, access in android.methods
            if access & ACC_NATIVE
        ]
        if not natives:
            continue
        answers = []
        for name, descriptor, static in natives:
            ours_descriptor = answer_for(android_name, our, name, descriptor)
            if ours_descriptor is None:
                answers.append(Answer(name, descriptor, static, None))
                continue
            params, result = split_descriptor(ours_descriptor)
            registered = "(" + "".join(params[1:]) + ")" + result
            answers.append(Answer(name, registered, static, ours_descriptor))
        total_methods += len(answers)
        total_answered += sum(1 for answer in answers if answer.ours is not None)
        lines.append(f"// {android_name} -> {our_name}")
        for method, answer in enumerate(answers):
            if answer.ours is not None:
                lines.append(f"static jmethodID method_{index}_{method};")
        lines.append(f"static jclass answers_{index};")
        lines.append("")
        for method, answer in enumerate(answers):
            lines += wrapper(index, method, answer)
            lines.append("")
        lines.append(f"static const struct kd_native table_{index}[] = {{")
        for method, answer in enumerate(answers):
            lines.append(f'    {{"{answer.name}", "{answer.descriptor}", (void *)answer_{index}_{method}}},')
        lines.append("};")
        lines.append("")
        lines.append(f"static int init_{index}(kd_jni env) {{")
        lines.append(
            "    jclass answers = KD_JNI(env, JNI_FIND_CLASS, jclass, const char *)"
            f'(env, "{our_name.replace(".", "/")}");'
        )
        lines.append("    if (!answers) {")
        lines.append("        KD_JNI0(env, JNI_EXCEPTION_CLEAR, void)(env);")
        lines.append("        return -1;")
        lines.append("    }")
        lines.append(
            f"    answers_{index} = KD_JNI(env, JNI_NEW_GLOBAL_REF, jobject, jobject)(env, answers);"
        )
        lines.append(f"    if (!answers_{index}) {{")
        lines.append("        KD_JNI0(env, JNI_EXCEPTION_CLEAR, void)(env);")
        lines.append("        return -1;")
        lines.append("    }")
        for method, answer in enumerate(answers):
            if answer.ours is None:
                continue
            lines.append(
                f"    method_{index}_{method} = KD_JNI(env, JNI_GET_STATIC_METHOD_ID, jmethodID, jclass, "
                f'const char *, const char *)(env, answers_{index}, "{answer.name}", "{answer.ours}");'
            )
            lines.append(f"    if (!method_{index}_{method}) {{")
            lines.append("        KD_JNI0(env, JNI_EXCEPTION_CLEAR, void)(env);")
            lines.append("        return -1;")
            lines.append("    }")
        lines.append("    return 0;")
        lines.append("}")
        lines.append("")
        entries.append((android_name, our_name, index, len(answers)))

    lines += [
        "struct kd_class {",
        "    const char *android_name;",
        "    const char *answers_name;",
        "    const struct kd_native *table;",
        "    int count;",
        "    int (*init)(kd_jni env);",
        "};",
        "static const struct kd_class classes[] = {",
    ]
    for android_name, our_name, index, count in entries:
        lines.append(
            f'    {{"{android_name.replace(".", "/")}", "{our_name.replace(".", "/")}", '
            f"table_{index}, {count}, init_{index}}},"
        )
    lines += [
        "    {0, 0, 0, 0, 0},",
        "};",
        "",
        (
            "KD_EXPORT int Java_org_kitedroid_nativecalls_Replace_replace("
            "kd_jni env, jclass self, jclass target) {"
        ),
        "    (void)self;",
        "    for (size_t i = 0; classes[i].android_name; i++) {",
        (
            "        jclass android = KD_JNI(env, JNI_FIND_CLASS, jclass, const char *)"
            "(env, classes[i].android_name);"
        ),
        "        if (!android) {",
        "            KD_JNI0(env, JNI_EXCEPTION_CLEAR, void)(env);",
        "            continue;",
        "        }",
        "        if (!KD_JNI(env, JNI_IS_SAME_OBJECT, jboolean, jobject, jobject)(env, target, android)) {",
        "            continue;",
        "        }",
        "        if (classes[i].init(env) != 0) {",
        "            return -1;",
        "        }",
        "        return kd_redirect_natives((void **)env, target, classes[i].table, classes[i].count);",
        "    }",
        "    return -1;",
        "}",
        "",
    ]
    into.parent.mkdir(parents=True, exist_ok=True)
    into.write_text("\n".join(lines))
    return len(entries), total_methods, total_answered


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--android-jar", type=Path, default=ANDROID_JAR)
    parser.add_argument("--classes", type=Path, default=CLASSES)
    parser.add_argument("--targets", type=Path, default=TARGETS)
    parser.add_argument("--into", type=Path, default=INTO)
    arguments = parser.parse_args(words)
    try:
        classes, methods, answered = make(
            arguments.android_jar, arguments.classes, arguments.targets, arguments.into
        )
    except (Problem, OSError, ValueError, KeyError) as problem:
        print(f"native_calls: {problem}", file=sys.stderr)
        return 1
    print(
        f"native_calls: {answered} of {methods} native methods in {classes} classes -> {arguments.into}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
