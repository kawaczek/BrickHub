#pragma once
#include <Arduino.h>

// Tiny JSON field extraction for the BrickRF line protocol.
// The host sends flat objects: {"cmd":"cc_scan","start":433000000,...}
// Full JSON parsing is unnecessary weight here; these helpers find a
// "key": value pair and parse it. Malformed input yields defaults and
// the caller answers with a JSON error.
namespace jsonmini {

// Extract a string value for key, e.g. "cmd":"ping" -> ping.
// JSON escapes are decoded (\" \\ \/ \b \f \n \r \t \uXXXX as UTF-8),
// so SSIDs/passwords with special characters survive the trip.
bool getString(const String& line, const char* key, String& out);
// Escape a string for embedding in a JSON string value (no quotes).
String escape(const String& s);
// Extract an integer value for key (may be negative).
bool getInt(const String& line, const char* key, int64_t& out);
// Extract an integer array for key into a malloc'd buffer.
// Returns element count, or -1 on error. Caller frees *out.
int getIntArray(const String& line, const char* key, int32_t** out);

}  // namespace jsonmini
