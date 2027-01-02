package org.kitedroid.text;

import android.graphics.Paint;
import android.graphics.Typeface;
import android.icu.text.DateFormatSymbols;
import java.util.Locale;
import java.util.TimeZone;

/**
 * Other scripts and places: a font or a language that the reduced tree lacks shows only as wrong text, never
 * as an error (M9.1).
 */
public final class ScriptsTest {
    /** Arabic, Hindi, Chinese, Japanese, Thai, Korean, Tamil and two emoji, one glyph each. */
    private static final String[] GLYPHS = {
        "ع", "ह", "中", "あ", "ก", "한", "த", "😀", "🪁",
    };

    public void testEveryScriptHasAGlyph() {
        Typeface.loadPreinstalledSystemFontMap();
        Paint paint = new Paint();
        for (String glyph : GLYPHS) {
            if (!paint.hasGlyph(glyph)) {
                throw new AssertionError("no font has " + glyph);
            }
        }
    }

    public void testMonthsAreNamedInTheLanguage() {
        for (String tag : new String[] {"ar", "hi", "zh", "ja"}) {
            String month = DateFormatSymbols.getInstance(Locale.forLanguageTag(tag)).getMonths()[0];
            // Without the language's data ICU answers with the root's "M01".
            if (month.isEmpty() || month.charAt(0) < 128 && !Character.isDigit(month.charAt(0))) {
                throw new AssertionError(tag + " names its first month " + month);
            }
            if (month.startsWith("M0")) {
                throw new AssertionError(tag + " has no month names: " + month);
            }
        }
    }

    public void testTimeZonesAreKnown() {
        for (String zone : new String[] {"Asia/Jakarta", "Europe/London", "Asia/Kathmandu"}) {
            if (!TimeZone.getTimeZone(zone).getID().equals(zone)) {
                throw new AssertionError("no time zone " + zone);
            }
        }
    }
}
