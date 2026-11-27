# NUmer Firebase Identity Bridge

NUmer, the university superapp, signs its users in with Firebase. When the bridge
is enabled, every Flutter route accepts the NUmer user's Firebase ID token as the
bearer token. The Telegram bot and the Mini App do not use the bridge and are
unchanged.

- **Telegram bot**: unchanged (long polling, `ADMIN_IDS` and the stored role).
- **Mini App**: unchanged (Telegram `initData` HMAC).
- **Flutter inside NUmer**: Firebase ID token, verified by this backend.
- **Flutter standalone host**: native email and password tokens, only in an
  explicitly enabled debug backend.

## How it works

Every Flutter endpoint goes through `require_flutter_user`
(`app/web/flutter_auth.py`), which resolves identity in this order:

1. **Firebase bridge** (`app/web/firebase_bridge.py`): when
   `FIREBASE_AUTH_ENABLED=true`, the web lifespan builds one verifier from the
   shared `numer_identity` library (NUmer repository, tag `identity-v0.1.0`).
   A token that does not verify as a Firebase token falls through to step 2.
   If Google's signing keys cannot be loaded the request is answered with 503.
2. **Native Flutter token**: accepted only when the development-only
   `FLUTTER_NATIVE_AUTH_ENABLED=true` flag is set under `LOG_LEVEL=DEBUG`.

## Token contract

The verifier accepts only a Firebase ID token that:

- is signed with RS256 by a current Google `securetoken` key (`kid` known);
- has `iss` `https://securetoken.google.com/<FIREBASE_PROJECT_ID>` and `aud`
  `<FIREBASE_PROJECT_ID>`;
- is not expired, and `iat` and `auth_time` are not in the future (30 s leeway);
- has a `sub` (the Firebase uid) of 1 to 128 characters;
- has no tenant and a sign-in provider other than `anonymous` or `custom`.

Unverified email addresses are allowed through the verifier; the bridge itself
checks `email_verified: true` everywhere the address matters. Roles come from
the `FIREBASE_ROLES_CLAIM` custom claim (a list of strings).

## User resolution

Inside a transaction advisory lock on `firebase:<issuer>:<uid>`:

1. find the `user_identities` row for `(issuer, uid)`; if it exists, that is the
   user;
2. otherwise, if the token's email is verified and at
   `@<FIREBASE_VERIFIED_EMAIL_DOMAIN>`, take a second lock on the lower-cased
   address and look for the user with that address and `is_verified` true. The
   new identity is attached to that user only when exactly one exists and it has
   no identity for this issuer yet. This is how a student who verified the same
   university address through the Telegram flow keeps one account;
3. otherwise create a new user with a negative `telegram_id`, `first_name` from
   the token name, `is_verified` true only for a verified university address,
   and the email stored only when no other user owns it, plus its identity row.

For an existing or attached user only `last_active_at` is written. Name, role,
Telegram id, password and other profile fields are never overwritten. A
blocked user gets 403 and does not fall through to native auth. Two Firebase
uids with the same address never share an account: the second one gets its own
user without the email.

`users.superapp_user_id` from the earlier bridge is no longer read and stays in
the schema.

## Role rule

The Flutter role is computed on every request from the token alone: `admin`
when `FIREBASE_ADMIN_ROLE` is in the roles claim, otherwise `user`. It is kept
on the request's user object as `effective_role` and never written to
`users.role`. Removing the claim in NUmer demotes the user on their next token.
A Telegram administrator whose account was attached by email is not an admin on
Flutter routes without the claim; Telegram surfaces keep using `ADMIN_IDS` and
the stored role.

The profile endpoint `GET /api/flutter/auth/session` returns `user_id`, `role`
(the effective role), `first_name` and `is_verified`, and never echoes the
token.

## Settings

| Var | Default | Meaning |
|-----|---------|---------|
| `FIREBASE_AUTH_ENABLED` | `false` | turns the bridge on |
| `FIREBASE_PROJECT_ID` | none | Firebase project id; required when enabled |
| `FIREBASE_ROLES_CLAIM` | `numer_roles` | custom claim holding the role list |
| `FIREBASE_ADMIN_ROLE` | `events:admin` | role value that maps to `admin` |
| `FIREBASE_VERIFIED_EMAIL_DOMAIN` | `nu.edu.kz` | domain trusted for attach and `is_verified` |

The project id is configuration, never a code default. Startup fails when the
bridge is enabled without one.

## Cutover checklist

- back up the database;
- apply the migration that adds `user_identities` (`20261127_0001`);
- set `FIREBASE_AUTH_ENABLED=true` and `FIREBASE_PROJECT_ID` on both the bot and
  web services, keep `FLUTTER_NATIVE_AUTH_ENABLED` false and `LOG_LEVEL` other
  than `DEBUG`, and redeploy;
- grant `events:admin` in NUmer's `numer_roles` claim to coordinators, and have
  them sign out and in so their token carries it;
- check `GET /api/flutter/auth/session` with a NUmer token for a student and a
  coordinator;
- `TRUSTED_PROXY_IPS` must still name the reverse proxy, or all users share one
  rate-limit bucket;
- a native Flutter tab needs no CORS or CSP change; a web view would need its
  exact origin added, never a wildcard.
