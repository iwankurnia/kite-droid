package org.kitedroid.services;

import java.lang.reflect.Method;
import java.util.Comparator;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.LongAdder;
import java.util.stream.Collectors;

/** What was asked for and not answered: the first place to look when an app misbehaves. */
final class CallLog {
    private final Map<Method, LongAdder> unanswered = new ConcurrentHashMap<>();
    private final Map<String, LongAdder> asked = new ConcurrentHashMap<>();
    /** Services that at least one handler stands behind. */
    private final Set<String> answered = ConcurrentHashMap.newKeySet();

    void unanswered(Method method) {
        count(unanswered, method);
    }

    void asked(String service) {
        count(asked, service);
    }

    void answered(String service) {
        answered.add(service);
    }

    /** The unanswered methods, then the services asked for that no handler stands behind; most used first. */
    String report() {
        Map<String, Long> methods = unanswered.entrySet().stream().collect(Collectors.toMap(
                call -> call.getKey().getDeclaringClass().getSimpleName() + "." + call.getKey().getName(),
                call -> call.getValue().sum(),
                Long::sum));
        Map<String, Long> services = asked.entrySet().stream()
                .filter(service -> !answered.contains(service.getKey()))
                .collect(Collectors.toMap(Map.Entry::getKey, service -> service.getValue().sum()));
        return "unanswered calls:\n" + lines(methods) + "services without a handler:\n" + lines(services);
    }

    private static <K> void count(Map<K, LongAdder> counts, K key) {
        counts.computeIfAbsent(key, ignored -> new LongAdder()).increment();
    }

    private static String lines(Map<String, Long> counts) {
        Comparator<Map.Entry<String, Long>> most = Map.Entry.comparingByValue(Comparator.reverseOrder());
        return counts.entrySet().stream()
                .sorted(most.thenComparing(Map.Entry.comparingByKey()))
                .map(entry -> String.format("%7d  %s%n", entry.getValue(), entry.getKey()))
                .collect(Collectors.joining());
    }
}
