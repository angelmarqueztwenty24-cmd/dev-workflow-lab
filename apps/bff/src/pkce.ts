import { createHash, randomBytes } from "node:crypto";

/** 32 random bytes as base64url: 43 characters, 256 bits, no padding. */
export function randomToken(): string {
  return randomBytes(32).toString("base64url");
}

/** RFC 7636 code verifier: 43 characters from the unreserved alphabet. */
export function newVerifier(): string {
  return randomToken();
}

/** RFC 7636 S256: BASE64URL(SHA256(verifier)). */
export function challengeFor(verifier: string): string {
  return createHash("sha256").update(verifier, "ascii").digest("base64url");
}
