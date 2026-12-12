# 0004: Keycloak as the identity provider

Status: Accepted (Lab 02)

## Context

Lab 01 trusted an `X-User-Id` header that anyone can forge. We agreed to use an open-source identity provider (IdP) instead of building one. Two candidates were compared: Keycloak and Zitadel.

## What we compared

| Question           | Keycloak                                              | Zitadel                                                     |
| ------------------ | ----------------------------------------------------- | ----------------------------------------------------------- |
| License            | Apache 2.0                                            | Core moved to AGPL 3.0 from v3 (2025); APIs and SDKs Apache |
| Footprint          | JVM, roughly 500 MB and up                            | Go binary, roughly 50 to 80 MB                              |
| Setup for a lab    | Realm JSON imported at startup; one container         | Needs a first-instance bootstrap and machine keys           |
| Protocols          | OIDC, SAML (IdP and SP), LDAP/AD federation, Kerberos | OIDC, SAML (IdP only), read-only LDAP sync                  |
| Community and docs | Since 2014, very large                                | Since about 2020, smaller                                   |
| Extensibility      | Java SPIs                                             | Runtime Actions (JS)                                        |

## Decision

Use **Keycloak 26.x** for the labs.

- The skills transfer: Keycloak is what most enterprises and federal environments already run, and SAML and LDAP federation matter in that world.
- A realm can be exported to one JSON file and imported on startup, so the lab's users are code in the repo, not clicks in a console.
- The AGPL does not affect an application that only validates tokens. It would matter if we modified and offered Zitadel as a service, which we do not.

## Consequences

- Heavier than Zitadel. The container sits behind a Compose profile (`idp`) so `just db-up` stays light.
- The API validates tokens with a public key set (JWKS). It never calls Keycloak per request, and it works with any OIDC provider. Swapping to Zitadel later changes configuration, not code.
- **Identity is the IdP's job, authorization stays in Postgres.** The API reads only `sub` from the token. Groups and roles remain in the database where row-level security can use them (ADR 0001), so the matrix is not duplicated in two systems.
- Lab users carry the same UUIDs as `db/seed/matrix.sql`, so `sub` equals `users.id` and no mapping table is needed yet.

## Revisit when

- Memory on laptops becomes a problem: Zitadel is the lighter swap.
- Real signup is needed: add just-in-time user provisioning from the `sub` claim.
- The web app arrives (Lab 04): add a browser client using the authorization code flow with PKCE.

## Sources

- Zitadel license announcement: https://zitadel.com/blog/apache-to-agpl
- Skycloak comparison (a Keycloak vendor, so read its framing with that in mind; its Zitadel license row is out of date): https://skycloak.io/blog/keycloak-vs-zitadel-comparison/
