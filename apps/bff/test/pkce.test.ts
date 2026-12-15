import { describe, expect, it } from "vitest";
import { challengeFor, newVerifier, randomToken } from "../src/pkce.ts";

describe("PKCE (RFC 7636)", () => {
  it("derives the S256 challenge from the RFC 7636 appendix B test vector", () => {
    const verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk";
    expect(challengeFor(verifier)).toBe("E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM");
  });

  it("makes verifiers of 43 characters from the unreserved base64url alphabet", () => {
    const v = newVerifier();
    expect(v).toMatch(/^[A-Za-z0-9_-]{43}$/);
  });

  it("never repeats a verifier or a random token", () => {
    expect(newVerifier()).not.toBe(newVerifier());
    expect(randomToken()).not.toBe(randomToken());
  });

  it("makes tokens with at least 256 bits of entropy", () => {
    // 32 bytes in base64url without padding is 43 characters.
    expect(randomToken()).toMatch(/^[A-Za-z0-9_-]{43,}$/);
  });
});
