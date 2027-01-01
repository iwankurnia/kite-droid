package androidx.annotation;

import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;

/** Named by Android's Wi-Fi classes, and not in its jar: javac wants it to read them without a warning. */
@Retention(RetentionPolicy.CLASS)
public @interface RequiresApi {
    int value() default 1;

    int api() default 1;
}
