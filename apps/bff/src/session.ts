import { randomToken } from "./pkce.ts";

export interface Tokens {
  accessToken: string;
  refreshToken?: string;
  idToken?: string;
  /** Epoch milliseconds when the access token expires. */
  expiresAt: number;
}

export interface Session {
  sub: string;
  tokens: Tokens;
  expiresAt: number;
}

export interface Pending {
  verifier: string;
  returnTo: string;
}

interface Options {
  ttlMs: number;
  pendingTtlMs?: number;
  now?: () => number;
}

/**
 * Server-side session store. The browser only ever holds the opaque session id in a cookie;
 * tokens never leave this process (ADR 0008). In memory on purpose: one process, and a restart
 * just means signing in again. A shared store (Redis) is the step for several replicas.
 */
export class SessionStore {
  private readonly sessions = new Map<string, Session>();
  private readonly pending = new Map<string, Pending & { expiresAt: number }>();
  private readonly ttlMs: number;
  private readonly pendingTtlMs: number;
  private readonly now: () => number;

  constructor(options: Options) {
    this.ttlMs = options.ttlMs;
    this.pendingTtlMs = options.pendingTtlMs ?? 10 * 60 * 1000;
    this.now = options.now ?? Date.now;
  }

  create(input: { sub: string; tokens: Tokens }): string {
    this.sweep();
    const id = randomToken();
    this.sessions.set(id, { ...input, expiresAt: this.now() + this.ttlMs });
    return id;
  }

  get(id: string): Session | undefined {
    const session = this.sessions.get(id);
    if (!session) return undefined;
    if (session.expiresAt <= this.now()) {
      this.sessions.delete(id);
      return undefined;
    }
    return session;
  }

  setTokens(id: string, tokens: Tokens): void {
    const session = this.get(id);
    if (session) session.tokens = tokens;
  }

  destroy(id: string): void {
    this.sessions.delete(id);
  }

  putPending(state: string, value: Pending): void {
    this.sweep();
    this.pending.set(state, { ...value, expiresAt: this.now() + this.pendingTtlMs });
  }

  /** Returns and removes the login attempt, so a state value works exactly once. */
  takePending(state: string): Pending | undefined {
    const found = this.pending.get(state);
    this.pending.delete(state);
    if (!found || found.expiresAt <= this.now()) return undefined;
    return { verifier: found.verifier, returnTo: found.returnTo };
  }

  /** Drop expired entries so the maps cannot grow without bound. O(n) per write. */
  private sweep(): void {
    const t = this.now();
    for (const [k, v] of this.sessions) if (v.expiresAt <= t) this.sessions.delete(k);
    for (const [k, v] of this.pending) if (v.expiresAt <= t) this.pending.delete(k);
  }
}
