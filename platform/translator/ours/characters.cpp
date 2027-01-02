// The questions bionic's wide character functions ask about a character, answered by ICU for C.
//
// Android answers them with ICU4X, which is written in Rust. Building it would need a second compiler for
// fifteen small functions. Both libraries read the same Unicode tables. ICU's general entry points
// (uprops.cpp) would bring its normaliser and its data file into libc, so the tables are read here the way
// that file does it.

#include <stdint.h>

#include "ucase.h"
#include "unicode/uchar.h"
#include "uprops.h"

// bionic's private/icu4x.h defines ICU's names again, so it cannot be included beside ICU: its functions are
// declared here. A change there is found by the linker, as all of them have C names.
extern "C" {

uint8_t __icu4x_bionic_general_category(uint32_t character) {
  return static_cast<uint8_t>(u_charType(character));
}

uint8_t __icu4x_bionic_east_asian_width(uint32_t character) {
  return (u_getUnicodeProperties(character, 0) & UPROPS_EA_MASK) >> UPROPS_EA_SHIFT;
}

uint8_t __icu4x_bionic_hangul_syllable_type(uint32_t character) {
  switch ((u_getUnicodeProperties(character, 2) & UPROPS_GCB_MASK) >> UPROPS_GCB_SHIFT) {
    case U_GCB_L:
      return U_HST_LEADING_JAMO;
    case U_GCB_V:
      // U+16D63 to U+16D6A are vowels for where text may break, but they are not Hangul.
      return character < 0x10000 ? U_HST_VOWEL_JAMO : U_HST_NOT_APPLICABLE;
    case U_GCB_T:
      return U_HST_TRAILING_JAMO;
    case U_GCB_LV:
      return U_HST_LV_SYLLABLE;
    case U_GCB_LVT:
      return U_HST_LVT_SYLLABLE;
    default:
      return U_HST_NOT_APPLICABLE;
  }
}

bool __icu4x_bionic_is_alphabetic(uint32_t character) {
  return u_isUAlphabetic(character);
}

bool __icu4x_bionic_is_default_ignorable_code_point(uint32_t character) {
  return (u_getUnicodeProperties(character, 1) & U_MASK(UPROPS_DEFAULT_IGNORABLE_CODE_POINT)) != 0;
}

bool __icu4x_bionic_is_lowercase(uint32_t character) {
  return ucase_hasBinaryProperty(character, UCHAR_LOWERCASE);
}

bool __icu4x_bionic_is_uppercase(uint32_t character) {
  return ucase_hasBinaryProperty(character, UCHAR_UPPERCASE);
}

bool __icu4x_bionic_is_alnum(uint32_t character) {
  return u_isalnumPOSIX(character);
}

bool __icu4x_bionic_is_blank(uint32_t character) {
  return u_isblank(character);
}

bool __icu4x_bionic_is_graph(uint32_t character) {
  return u_isgraphPOSIX(character);
}

bool __icu4x_bionic_is_print(uint32_t character) {
  return u_isprintPOSIX(character);
}

bool __icu4x_bionic_is_xdigit(uint32_t character) {
  return u_isxdigit(character);
}

bool __icu4x_bionic_is_white_space(uint32_t character) {
  return u_isUWhiteSpace(character);
}

uint32_t __icu4x_bionic_to_upper(uint32_t character) {
  return static_cast<uint32_t>(u_toupper(character));
}

uint32_t __icu4x_bionic_to_lower(uint32_t character) {
  return static_cast<uint32_t>(u_tolower(character));
}

}  // extern "C"
