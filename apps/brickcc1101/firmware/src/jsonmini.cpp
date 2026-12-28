#include "jsonmini.h"

namespace {
// Position just after `"key"` and the following ':', or -1.
int valuePos(const String& line, const char* key) {
  String needle = String("\"") + key + "\"";
  int i = line.indexOf(needle);
  if (i < 0) return -1;
  i = line.indexOf(':', i + needle.length());
  if (i < 0) return -1;
  i++;
  while (i < (int)line.length() && (line[i] == ' ' || line[i] == '\t')) i++;
  return i;
}
}  // namespace

bool jsonmini::getString(const String& line, const char* key, String& out) {
  int i = valuePos(line, key);
  if (i < 0 || i >= (int)line.length() || line[i] != '"') return false;
  out = "";
  for (i++; i < (int)line.length(); i++) {
    char c = line[i];
    if (c == '"') return true;
    if (c != '\\') {
      out += c;
      continue;
    }
    if (++i >= (int)line.length()) return false;
    switch (line[i]) {
      case '"': out += '"'; break;
      case '\\': out += '\\'; break;
      case '/': out += '/'; break;
      case 'b': out += '\b'; break;
      case 'f': out += '\f'; break;
      case 'n': out += '\n'; break;
      case 'r': out += '\r'; break;
      case 't': out += '\t'; break;
      case 'u': {
        if (i + 4 >= (int)line.length()) return false;
        uint32_t cp = 0;
        for (int k = 1; k <= 4; k++) {
          char h = line[i + k];
          cp <<= 4;
          if (h >= '0' && h <= '9') cp += h - '0';
          else if (h >= 'a' && h <= 'f') cp += h - 'a' + 10;
          else if (h >= 'A' && h <= 'F') cp += h - 'A' + 10;
          else return false;
        }
        i += 4;
        if (cp < 0x80) {
          out += (char)cp;
        } else if (cp < 0x800) {
          out += (char)(0xC0 | (cp >> 6));
          out += (char)(0x80 | (cp & 0x3F));
        } else {
          out += (char)(0xE0 | (cp >> 12));
          out += (char)(0x80 | ((cp >> 6) & 0x3F));
          out += (char)(0x80 | (cp & 0x3F));
        }
        break;
      }
      default: return false;
    }
  }
  return false;  // unterminated string
}

String jsonmini::escape(const String& s) {
  String out;
  for (size_t i = 0; i < s.length(); i++) {
    unsigned char c = (unsigned char)s[i];
    switch (c) {
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\b': out += "\\b"; break;
      case '\f': out += "\\f"; break;
      case '\n': out += "\\n"; break;
      case '\r': out += "\\r"; break;
      case '\t': out += "\\t"; break;
      default:
        if (c < 0x20) {
          char buf[8];
          snprintf(buf, sizeof(buf), "\\u%04x", c);
          out += buf;
        } else {
          out += (char)c;  // UTF-8 bytes pass through
        }
    }
  }
  return out;
}

bool jsonmini::getInt(const String& line, const char* key, int64_t& out) {
  int i = valuePos(line, key);
  if (i < 0) return false;
  bool neg = false;
  if (i < (int)line.length() && line[i] == '-') {
    neg = true;
    i++;
  }
  if (i >= (int)line.length() || !isDigit(line[i])) return false;
  int64_t v = 0;
  while (i < (int)line.length() && isDigit(line[i])) {
    v = v * 10 + (line[i] - '0');
    i++;
  }
  out = neg ? -v : v;
  return true;
}

int jsonmini::getIntArray(const String& line, const char* key,
                          int32_t** out) {
  *out = nullptr;
  int i = valuePos(line, key);
  if (i < 0 || i >= (int)line.length() || line[i] != '[') return -1;
  int end = line.indexOf(']', i);
  if (end < 0) return -1;
  // Count numbers first.
  int count = 0;
  for (int j = i + 1; j < end; j++) {
    if (isDigit(line[j]) && !isDigit(line[j - 1])) count++;
  }
  if (count == 0) return 0;
  int32_t* buf = (int32_t*)malloc(sizeof(int32_t) * count);
  if (!buf) return -1;
  int n = 0;
  int j = i + 1;
  while (j < end && n < count) {
    while (j < end && line[j] != '-' && !isDigit(line[j])) j++;
    if (j >= end) break;
    bool neg = false;
    if (line[j] == '-') {
      neg = true;
      j++;
    }
    int64_t v = 0;
    bool any = false;
    while (j < end && isDigit(line[j])) {
      v = v * 10 + (line[j] - '0');
      j++;
      any = true;
    }
    if (any) buf[n++] = (int32_t)(neg ? -v : v);
  }
  *out = buf;
  return n;
}
