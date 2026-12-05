// Host test for xteink/orbify/SignInReason.h: a failed BookOrbit sign-in names one of the causes
// the reader can act on, and its log code never carries anything the reader typed.
#include <cstdio>
#include <cstring>

#include "SignInReason.h"

using orbify::sign_in::classify;
using orbify::sign_in::code;
using orbify::sign_in::Reason;

static int failures = 0;
#define EXPECT(cond)                                              \
  do {                                                            \
    if (!(cond)) {                                                \
      std::fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #cond); \
      ++failures;                                                 \
    }                                                             \
  } while (0)

int main() {
  // Wrong password or username: the server answers 401 (403 from a proxy in front of it).
  EXPECT(classify(401, false, false, false) == Reason::WrongCredentials);
  EXPECT(classify(403, false, false, false) == Reason::WrongCredentials);
  // No HTTP answer: refused, reset, no route, timed out.
  EXPECT(classify(0, false, false, false) == Reason::Unreachable);
  EXPECT(classify(-1, false, false, false) == Reason::Unreachable);
  // Any other answer is the server's, with its status.
  EXPECT(classify(500, false, false, false) == Reason::ServerReply);
  EXPECT(classify(404, false, false, false) == Reason::ServerReply);
  EXPECT(classify(502, false, false, false) == Reason::ServerReply);
  // An answer that is not the auth reply.
  EXPECT(classify(200, false, false, false) == Reason::BadReply);
  EXPECT(classify(200, false, false, true) == Reason::BadReply);
  EXPECT(classify(0, false, false, true) == Reason::BadReply);
  // Refusals before sending outrank the transport result.
  EXPECT(classify(0, true, false, false) == Reason::LowMemory);
  EXPECT(classify(0, false, true, false) == Reason::NoCredentials);
  EXPECT(classify(401, true, true, false) == Reason::NoCredentials);

  // Codes are distinct fixed words: lower-case letters and dashes only.
  const Reason all[] = {Reason::WrongCredentials, Reason::Unreachable, Reason::ServerReply,
                        Reason::BadReply,         Reason::LowMemory,   Reason::NoCredentials};
  for (const Reason a : all) {
    const char* c = code(a);
    EXPECT(c && *c && std::strcmp(c, "unknown") != 0);
    for (const char* p = c; *p; ++p) EXPECT((*p >= 'a' && *p <= 'z') || *p == '-');
    for (const Reason b : all)
      if (a != b) EXPECT(std::strcmp(c, code(b)) != 0);
  }
  EXPECT(std::strcmp(code(Reason::WrongCredentials), "wrong-credentials") == 0);
  EXPECT(std::strcmp(code(Reason::Unreachable), "unreachable") == 0);

  if (failures) return 1;
  std::puts("sign_in_reason_test: ok");
  return 0;
}
