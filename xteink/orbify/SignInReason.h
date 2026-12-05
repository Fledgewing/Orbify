#pragma once
// SPDX-License-Identifier: GPL-3.0-or-later
// BookSync: why a BookOrbit sign-in (Settings > BookOrbit Sync > Authenticate) failed, in one of
// a few words the reader can act on, and a short log code.
//
// Before this, a failed sign-in drew the client's long sync-error sentence on one line, cut off at
// both screen edges ("...'t reach the sync server. Check WiFi and the serv..."), and logged nothing
// above debug level, so neither the reader nor a log said which of the three common causes it was.
// The code is a fixed word and the HTTP status: never the username, password or server address.
//
// Pure: no Arduino, no client types, so the host test (xteink/test/sign_in_reason_test.cpp) runs it.

namespace orbify {
namespace sign_in {

enum class Reason {
  WrongCredentials,  // the server answered 401/403: wrong username or password
  Unreachable,       // no HTTP answer at all: no route, refused, reset, timed out, TLS failed
  ServerReply,       // some other HTTP status
  BadReply,          // 200, but not the auth reply (wrong server, proxy page, oversized body)
  LowMemory,         // the request was refused before sending: not enough heap
  NoCredentials,     // username or password not set
};

// The client's outcome, reduced to what the reason depends on.
//   httpCode         the HTTP status, or <= 0 when no answer arrived
//   lowMemory        the client refused for memory (before or while reading)
//   noCredentials    nothing to send
//   unreadableReply  an answer came but was not the auth reply (bad JSON, oversized body)
inline Reason classify(const int httpCode, const bool lowMemory, const bool noCredentials,
                       const bool unreadableReply) {
  if (noCredentials) return Reason::NoCredentials;
  if (lowMemory) return Reason::LowMemory;
  if (unreadableReply) return Reason::BadReply;
  if (httpCode <= 0) return Reason::Unreachable;
  if (httpCode == 401 || httpCode == 403) return Reason::WrongCredentials;
  if (httpCode == 200) return Reason::BadReply;
  return Reason::ServerReply;
}

// The log code: a fixed word, safe to log and to report.
inline const char* code(const Reason reason) {
  switch (reason) {
    case Reason::WrongCredentials:
      return "wrong-credentials";
    case Reason::Unreachable:
      return "unreachable";
    case Reason::ServerReply:
      return "server-reply";
    case Reason::BadReply:
      return "bad-reply";
    case Reason::LowMemory:
      return "low-memory";
    case Reason::NoCredentials:
      return "no-credentials";
  }
  return "unknown";
}

}  // namespace sign_in
}  // namespace orbify
