package androidx.annotation;

/**
 * Only to compile against, and in no jar of ours: Android's own classes are annotated with it, and javac
 * warns of an annotation it cannot find (T73). An app that has androidx brings the real one.
 */
public @interface IntRange {
    long from() default Long.MIN_VALUE;

    long to() default Long.MAX_VALUE;
}
