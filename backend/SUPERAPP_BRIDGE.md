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
   `FLUTTER_NATIVE_AUTH_ENABLED=true` flag is set under `APP_ENV=development`.

## Token contract

The verifier accepts only a Firebase ID token that:

- is signed with RS256 by a current Google `securetoken` key (`kid` known);
- has `iss` `https://securetoken.google.com/<FIREBASE_PROJECT_ID>` and `aud`
  `<FIREBASE_PROJECT_ID>`;
- is not expired, and `iat` and `auth_time` are not in the future (30 s leeway);
- has a `sub` (the Firebase uid) of 1 to 128 characters;
- has no tenant and a sign-in provider other than `anonymous` or `custom`.

Valid tokens can read Events. Event writes, cover uploads and Telegram linking
require a nonempty email with `email_verified: true` in the current token. An
unverified token receives 403 on those routes. The university domain restriction
below still applies to linking a verified local user by email. Roles come from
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
(the effective role), `first_name`, `is_verified` and `telegram_linked`
(`telegram_id > 0`), and never echoes the token.

## Telegram link

A NUmer user can attach their Firebase identity to the Telegram account they
already use with the bot, so their Telegram events and requests show in NUmer.

1. `POST /api/flutter/auth/telegram-link` (Firebase sessions only; a native
   token gets 403, a user already on a Telegram account 409, and 503 when the
   bot username is unknown) stores a code at `telegram_link:<code>` in Redis
   for 600 seconds, holding the token's issuer, uid and verified email, and
   returns `{"url": "https://t.me/<bot>?start=link_<code>", "expires_in": 600}`.
2. The bot (`app/handlers/telegram_link.py`, private chats) reads the code and
   asks "Link this Telegram account to the NUmer account a***@nu.edu.kz?" with
   Link and Cancel buttons. Cancel deletes the code.
3. Link deletes the code (`GETDEL`, so a code works once) and, under the same
   `firebase:<issuer>:<uid>` advisory lock as user resolution, answers one of:
   - `linked`: the identity row is added for the Telegram user, or moved to it
     from an empty Firebase-provisioned user, which is then deleted. Its
     moderation history (approvals, moderation and audit log actors, comment
     and rating deletions, user blocks) and any owned clubs or registered chats
     move to the Telegram user first, in the same transaction;
   - `already_linked`: the identity already points at this Telegram user;
   - `taken`: this Telegram user already has a NUmer identity, or the NUmer
     identity belongs to another Telegram account;
   - `account_deleted`: NUmer already deleted this account (see
     [Account deletion](#account-deletion)); nothing is linked;
   - `content_conflict`: the identity belongs to a Firebase-provisioned user
     with events, favorites, reminders, ratings, comments, friendships, friend
     requests or friend invites, or with a password. Nothing is merged and
     both users stay as they were.

Linking never reads or writes `users.role`, `is_verified` or `email` of either
user, so a Telegram administrator is not an admin on Flutter routes without
the claim. `users.superapp_user_id` is left untouched. There is no unlink.

Accepted risk: the code is a bearer secret. Whoever opens the link within 10
minutes can attach their own Telegram account to that NUmer identity; the
confirmation only shows the masked email.

## Account deletion

When a NUmer account is deleted, NUmer posts a signed `account.deleted` event
to `POST /internal/v1/account-events` (`app/web/routers/account_events.py`,
left out of the API description). The handler checks the signature over the
raw body with `numer_identity.verify_account_event` and `ACCOUNT_EVENTS_SECRET`.
It returns 503 without a secret and 401 for an invalid, missing or expired
signature. Under the `firebase:<issuer>:<uid>` advisory lock it finds the user
through `user_identities`
(`app/services/account_deletion.py`):

- no identity: nothing to delete;
- a user the bridge provisioned (`telegram_id = -id`, no password): their
  published events (approved, archived, or cancelled after approval) move to
  the removed user. Every other submission (pending, needs changes,
  resubmitted, rejected, cancelled before approval, and draft updates) is
  deleted, with a `deleted` sync job that removes its Telegram cards and cover,
  so a moderator can never publish it. Then the user row is deleted. The
  database deletes their identity, favorites, reminders, comments, ratings,
  friendships, friend requests and invites, privacy settings and codes, and sets
  to null their id on analytics and activity rows, moderation and audit actors,
  approvals, clubs and chats;
- any other user (a Telegram account, including one logged out of the Mini App,
  or an email and password account the identity was attached to): only that
  identity row is deleted. The account and everything made with it stay.

The removed user is one row the `20261128_0001` migration adds: `telegram_id =
-(2**62)`, `first_name = 'Removed user'`, blocked, unverified, role `user`. Code
looks it up by `telegram_id`, never by id. Events moved to it stay published
with their own organizer name.

`account.disabled` only records the event. Each handled event id is stored in
`processed_account_events` in the same transaction as the deletion. Successful
delivery and redelivery both return 204. See the [account events operations
guide](../docs/INFRASTRUCTURE.md#account-events) for issuer mismatch and retries.

Once `deleted_<uid>` is recorded, the Firebase bridge checks it under the same
advisory lock and returns 401 for any token for that uid, even if Firebase
still considers it valid. The check runs before identity resolution, including
attachment by verified university email. A previously issued Telegram link
code returns `account_deleted`.

A Telegram user logged out of the Mini App has `telegram_id` set to minus
their Telegram id. If that Telegram id equals their local `users.id` and they
have no password, the deletion takes them for a provisioned user and deletes
them. Telegram ids are far larger than local ids, so this is not expected.

## Settings

| Var | Default | Meaning |
|-----|---------|---------|
| `FIREBASE_AUTH_ENABLED` | `false` | turns the bridge on |
| `FIREBASE_PROJECT_ID` | none | Firebase project id; required when enabled |
| `FIREBASE_ROLES_CLAIM` | `numer_roles` | custom claim holding the role list |
| `FIREBASE_ADMIN_ROLE` | `events:admin` | role value that maps to `admin` |
| `FIREBASE_VERIFIED_EMAIL_DOMAIN` | `nu.edu.kz` | domain trusted for attach and `is_verified` |
| `ACCOUNT_EVENTS_SECRET` | none | shared with NUmer to verify account events, required when enabled outside `APP_ENV=development` |

The project id is configuration, never a code default. Startup fails when the
bridge is enabled without one, or without `ACCOUNT_EVENTS_SECRET` outside
`APP_ENV=development`.

## Cutover checklist

- back up the database;
- apply the migrations that add `user_identities` (`20261127_0001`) and the
  account events table with the removed user (`20261128_0001`);
- set `FIREBASE_AUTH_ENABLED=true`, `FIREBASE_PROJECT_ID` and
  `ACCOUNT_EVENTS_SECRET` (the value NUmer holds for the `events` module) on
  both the bot and web services, keep `FLUTTER_NATIVE_AUTH_ENABLED` false, and redeploy;
- grant `events:admin` in NUmer's `numer_roles` claim to coordinators, and have
  them sign out and in so their token carries it;
- check `GET /api/flutter/auth/session` with a NUmer token for a student and a
  coordinator;
- add the `events` target with `https://<events host>/internal/v1/account-events`
  to NUmer's `ACCOUNT_EVENT_TARGETS` and deploy NUmer's functions;
- `TRUSTED_PROXY_IPS` must still name the reverse proxy, or all users share one
  rate-limit bucket;
- a native Flutter tab needs no CORS or CSP change; a web view would need its
  exact origin added, never a wildcard.
