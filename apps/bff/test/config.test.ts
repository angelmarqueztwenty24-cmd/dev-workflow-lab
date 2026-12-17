import { describe, expect, it } from "vitest";
import { loadConfig } from "../src/config.ts";

describe("loadConfig", () => {
  it("has working defaults for the local stack on the registered ports", () => {
    const { config, port } = loadConfig({});
    expect(port).toBe(47104);
    expect(config.issuer).toBe("http://127.0.0.1:47103/realms/lab");
    expect(config.apiBaseUrl).toBe("http://127.0.0.1:47101");
    // The browser enters through the web app (Lab 05), which proxies /auth to this server.
    expect(config.redirectUri).toBe("http://127.0.0.1:47105/auth/callback");
    expect(config.clientId).toBe("lab-bff");
    expect(config.cookieSecure).toBe(false);
  });

  it("can be reached directly on its own port by setting the public URL", () => {
    const { config } = loadConfig({ LAB_BFF_PUBLIC_URL: "http://127.0.0.1:47104" });
    expect(config.redirectUri).toBe("http://127.0.0.1:47104/auth/callback");
  });

  it("derives the Keycloak endpoints from the issuer", () => {
    const { config } = loadConfig({ LAB_OIDC_ISSUER: "https://idp.example/realms/x" });
    expect(config.authorizationEndpoint).toBe(
      "https://idp.example/realms/x/protocol/openid-connect/auth",
    );
    expect(config.tokenEndpoint).toBe("https://idp.example/realms/x/protocol/openid-connect/token");
  });

  it("reads overrides from the environment", () => {
    const { config, port } = loadConfig({
      LAB_BFF_PORT: "50000",
      LAB_API_URL: "http://api:8000",
      LAB_BFF_CLIENT_SECRET: "s3cret",
      LAB_BFF_PUBLIC_URL: "https://app.example",
      LAB_BFF_COOKIE_SECURE: "1",
    });
    expect(port).toBe(50000);
    expect(config.apiBaseUrl).toBe("http://api:8000");
    expect(config.clientSecret).toBe("s3cret");
    expect(config.redirectUri).toBe("https://app.example/auth/callback");
    expect(config.cookieSecure).toBe(true);
  });

  it("rejects a port that is not a number", () => {
    expect(() => loadConfig({ LAB_BFF_PORT: "not-a-number" })).toThrow(/LAB_BFF_PORT/);
  });
});
