# Student Events Product Specification

Canonical product behavior and business rules. Infrastructure belongs in [INFRASTRUCTURE.md](./INFRASTRUCTURE.md); the public system map is in [README.md](../README.md).

## Product surfaces

- **Telegram Mini App:** student discovery, event details, favorites, registration links, sharing, reminders, reviews, friends, privacy settings, and the web admin area.
- **NUmer Events module:** event discovery, a Going list that is the same record as the Mini App favorites and works offline, event submissions, ownership-based management and published-event update drafts. Administrators also get moderation and analytics in the title menu. The standalone host is for development.
- **Telegram bot:** group connection through a minimal-rights `startgroup` link, an in-group setup panel, permission checks, category selection, dashboard recreation, and dashboard event pages.
- **Add-to-group page:** the public `/add-to-group` page and the `EventsAddToGroupScreen` the NUmer host opens explain what the bot does and sees, the rights it asks for and how to remove it.
- **Background services:** reminder delivery and PostgreSQL-backed event synchronization to Telegram.

Events are submitted and changed in NUmer. The older submission and moderation bot routers exist in the source tree but are not registered at startup.

Moderators decide in NUmer or in the bot. Every new or changed request is sent to each moderator with a known Telegram account, with Approve, Needs changes and Reject under it; the last two ask for a comment as a reply. `/moderate` sends the waiting requests again. Both ways use the same code, so a second decision is refused and the bot says who decided. A button decides only about the version its card shows; when the request changed since, the bot sends the new version instead.

The bot cannot see a NUmer token, so the web service remembers for 14 days that a user moderates (`users.moderates_until`), renews it when the user opens Events and forgets it at the first request without the role. Telegram IDs in `ADMIN_IDS` moderate too.

The Flutter feature uses NUmer's Firebase account in the host. For a new identity, the bridge can attach a verified NU email to exactly one verified local account if that account has no identity from the same issuer. The Flutter role comes from the NUmer token on each request.

A NUmer user can also link the Telegram account they already use with the bot. NUmer opens a one-time bot link that works for 10 minutes. The bot asks one question: it shows the name and masked email of the NUmer account, warns to continue only if the person opened the link themselves, and says how many NUmer events will be joined. After Link, both sides are one account with the same events, favorites, reminders, reviews and friends. Where both had a favorite, reminder or review for one event, the Telegram one stays. A block on either side stays and administrator roles never move. The bot refuses when either side is already linked elsewhere, or when both have their own email and password. The person can unlink with `/unlink`, with the button in the bot or in NUmer: everything stays with the Telegram account and NUmer starts empty. Linking is optional: without it a student still browses events and submits requests in NUmer.

Deleting a NUmer-only account removes its sign-in, favorites, reminders, reviews, friends, privacy settings and unpublished submissions. Previously published events, including archived events and events cancelled after approval, keep their organizer name and move to “Removed user”. For a linked Telegram or password account, deletion removes only the NUmer identity. See the [deletion rules](../backend/SUPERAPP_BRIDGE.md#account-deletion).

## Roles and identity

- A Telegram user exchanges fresh, correctly signed Telegram `initData` for a revocable Mini App session.
- A university-email user registers with an NU email address, verifies that same stored address, and signs in with a password.
- Telegram and email credentials resolve to one user record when linked through supported flows.
- Standalone Flutter native authentication requires `APP_ENV=development` and `FLUTTER_NATIVE_AUTH_ENABLED=true`.
- NUmer users can read Events with any valid Firebase token. Event writes, cover uploads and Telegram linking require a verified email in the current token.
- Regular users can mutate only their own event drafts, reviews, friendships, reminders, favorites, and profile settings.
- Administrator access is determined on the server. Client-provided role values are never authoritative.
- Logout ends the Mini App login, and a password reset does the same for the account. Reminders and notices keep arriving in Telegram.
- Logging in joins what the Telegram account had before with the email account. After a logout, logging in to another account or registering a new one leaves the old account whole; its reminders stop until its next login.
- Registering with an email that already has an account gives the usual answer, and the owner gets an email that says so and how to set a password.

Verification and reset codes are single-use, expire after their configured TTL, and are bound to their intended account. Resending a verification code must not redirect a code to a different address. Authentication delivery failures must be visible to the requesting client; production email must use configured SMTP rather than console delivery.

## Event lifecycle

```text
create -> pending -> approved
                  -> rejected
                  -> needs_changes -> resubmitted -> approved/rejected/needs_changes

approved edit -> new pending child draft -> approved merge or rejected draft
approved/pending/needs_changes/resubmitted -> cancelled -> deleted retirement
rejected -> deleted retirement
```

Rules:

- Creation and resubmission accept a client request ID. Repeating the same request with the same payload returns the existing result; reusing the ID for a different payload is rejected.
- A cover reference is short-lived, owned by one user, atomically single-use, and redeemed before an event mutation commits.
- Event dates, times, and location overlaps are validated on the server in `Asia/Almaty`. End time must be after start time on the same event date.
- Events whose end time has passed cannot be approved.
- An end before the start is on the next day and may be at 06:00 at the latest. Such an event holds its place until then.
- A request nobody has answered can still be corrected and stays pending. A decision made in NUmer names the version it was made about, and a request that changed since is refused with `changed_meanwhile`.
- The moderation note, IT equipment and materials go only to the creator and the coordinators. Anyone else gets no such fields.
- Only approved, non-deleted events are public in the Mini App, direct detail routes, registration links, Telegram pages, and dashboards.
- Editing an approved event creates a child draft. The published parent stays visible until an administrator approves the draft, then the draft is merged into the parent and retired.
- A published event has one edit waiting for approval. In NUmer the pencil opens that edit, or the one sent back for changes, so a second edit contains the first and replaces it. An approved edit is part of the published event and a rejected one is left out, so then the form shows the published event.
- The app names the draft its form showed in `base_event_id`. A field the form left untouched keeps the value of the draft that waits, the cover included. Without a `base_event_id`, as an older app sends it, the published event counts as what the form showed. An edit never conflicts with the time slot of its own event or draft.
- Rejected or cancelled events are unpublished. Scheduled reminders are cancelled when an event is rejected, cancelled, or deleted.
- Ordinary event deletion is a soft retirement that retains moderation, audit and analytics history. Deleting a NUmer-only account hard-deletes that account's unpublished submissions.
- Concurrent moderator decisions are serialized. A stale second decision receives a conflict response and cannot overwrite the first result silently.
- Event changes create durable synchronization jobs in the same database transaction as the state mutation.

## Student event interactions

- Search and filters operate only on approved events and support bounded pagination.
- Opening an event records an interaction. A user may review only an approved event they have interacted with.
- One user has at most one rating and one comment per event; a later submission updates that review.
- The Mini App backend records favorites, reminder creation, registration clicks and shares. The registration count reflects recorded clicks.
- Reminder creation rejects unavailable or ended events and prevents duplicates for the same event and offset.
- The Mini App opens the organizer's external link and sends the click to the backend separately.
- Notifications and deep links targeting a deleted, rejected, or inaccessible event must resolve to an unavailable state without exposing event content.

## Friends and privacy

- A user can search visible profiles, send, accept, decline, or cancel requests, remove friends, and create or revoke invite links.
- A canonical database lock serializes actions for a user pair. Opposite-direction requests cannot create duplicate friendships or contradictory pending requests.
- Invite tokens are unguessable bearer links. Anyone holding a valid unrevoked link can claim it; the owner must revoke a link that was shared unintentionally. The product does not promise recipient-bound public invites.
- `show_profile_to_friends=false` hides the profile from search and returns a restricted public summary to other users.
- Friend-list visibility supports public, friends-only, and private.
- The server builds the friends-going list from favorites and checks each friend's favorites visibility setting.
- Friend and request collections are bounded and paginated.

## Telegram groups and dashboards

- One `dashboard_messages` row exists per connected chat.
- The add-to-group link asks Telegram for only `delete_messages` and `pin_messages`. Pinning is optional.
- Group settings live only in the group. Only chat administrators (anonymous ones included) and global bot admins can change them; the panel says so.
- The setup panel is for groups and supergroups. Channels are recorded without a panel because it would reach every subscriber.
- The bot acts only on its commands, buttons and service updates. As an admin it receives group messages but stores none of their content; it records only the time of the last activity, plus the Telegram ID and profile (name, username, language) of anyone who adds it or uses its group commands (`/settings`, `/dashboard`, `/register_chat`, `/categories`).
- A group migrated to a supergroup keeps its chat row, category settings and chat analytics under the new Telegram ID. Dashboard and event page message IDs are dropped and the dashboard is posted again.
- A group must grant the bot the required edit/delete permissions; pin permission is tracked separately because Telegram chat types differ.
- Category filters determine which approved events appear in each dashboard.
- An event mutation enqueues a durable sync job; the worker updates event pages, their picture included, and schedules dashboard refreshes. New event pages arrive without a sound. When a group changes its categories, the pages of coming events follow; its first choice brings the dashboard alone.
- An unchanged dashboard is written once an hour and pinned only when it is new. A manually deleted one is recreated within that hour, by `/dashboard` or by Recreate dashboard in `/settings`, and the stored message ID is replaced.
- The bot removes the chat and its chat-scoped analytics on a membership removal update. A pin failure records `can_pin_messages=false` and keeps the newly sent dashboard.
- Sync jobs use database claiming and a five-minute processing lease so multiple application instances do not process an active job simultaneously. An expired lease is returned to pending after a worker crash.
- Telegram delivery is at-least-once. A crash after Telegram accepts a request but before the database acknowledgement can produce a duplicate message; reconciliation must use stored message IDs and subsequent refreshes.

## Reminders and realtime state

- Due reminders are claimed with row locking and `SKIP LOCKED`, allowing multiple workers without sending the same actively claimed row concurrently.
- Successful deliveries become `sent`; event retirement cancels scheduled reminders. A passing error is tried again until the event starts, a refusal by Telegram makes the reminder `failed`.
- A moved event takes its reminders along. One already sent rings again before the new time.
- A NUmer user chooses where reminders of the Going list come from: the phone (the default) or Telegram. For Telegram the server keeps three reminders per event, at the times NUmer uses: an hour before, the evening before and that morning. Reminders set by hand in the Mini App always come from Telegram.
- When a published event is cancelled or gets a new time or place, everyone with a Telegram account who goes is told once in Telegram. The person who submitted it is not.
- A process crash after Telegram accepts a reminder but before the transaction commits can still cause a duplicate delivery. This is an external acknowledgement boundary, not an exactly-once guarantee.
- The Mini App compares a database-backed sync version and listens for SSE updates.
- Mini App SSE connections use short-lived, one-time stream tickets. Flutter's separate updates stream uses a bearer token in the authorization header.
- Reconnect creates a new ticket and triggers normal refresh/version reconciliation, so missed or duplicate signals do not become the source of truth.
- Flutter clears session-scoped private cache when identity changes or a session expires and refetches server-authoritative state after mutations. In a host the saved events carry the account and role they belong to, so they survive a restart for that account only.
- Flutter compares the events a host user goes to with every list and live update. A moved event is handed to the host again, and a cancelled, deleted or hidden one is marked as cancelled once the server says so for that event.

## Append-only records

- Ordinary event operations retain `event_analytics`, `moderation_logs`, and `audit_logs`. Chat removal deletes chat-scoped analytics, and hard-deleting unpublished submissions during account deletion cascades to their analytics and moderation logs.
- Event retirement must not cascade-delete these records.
- Administrative deletion of a review is a moderated soft deletion where supported; the associated audit record is retained.
- Analytics counters are derived from recorded actions and must not be treated as authentication or authorization evidence.

## Required edge-case outcomes

| Case | Required outcome |
| --- | --- |
| Approval after event end | Reject the transition; the event stays unpublished. |
| Edit approved event | Keep the published parent visible; moderate a separate child draft that contains the one still waiting. |
| Bot loses admin permissions | Record degraded permissions or deactivate the chat, retry safely, and expose the condition to admins. |
| Dashboard message manually deleted | Recreate it, store the replacement ID, and attempt to pin it. |
| Two administrators moderate one event | Serialize with the database lock; the stale action receives `409 Conflict`. |
| Reminder belongs to rejected/deleted event | Cancel it before delivery. |
| Notification targets unavailable event | Show unavailable/not found without private event data. |
| Registration link fails after publication | The event detail stays available. The click is recorded independently of the external site's availability. |
| Verification/reset code replay | Reject after first successful use. |
| Opposite-direction friend requests | Resolve under one pair lock without duplicate requests or friendships. |
| Public invite claimed by unintended user | Claim is valid for the bearer; owner can revoke unused links. Recipient-bound invites are not promised. |
| Creation/resubmission timeout and retry | Same request ID and payload returns the existing event; a changed payload conflicts. |
| Repeated staged cover token | Only one atomic redemption succeeds. |
| Same-day timezone boundary | Validate and render using `Asia/Almaty`. |
| SSE disconnect during transition | Reconnect with a new ticket and reconcile from sync version/API state. |
| Worker crash after Telegram action | Accept possible duplicate delivery; reconcile on later refresh using stored state. |
| Account switch with cached data | Remove session-scoped private cache before rendering the next account. |
| Multiple sync workers | Claim jobs with row locks and recover only expired processing leases. |

## Primary API groups

| Prefix | Purpose |
| --- | --- |
| `/api/auth` | Telegram session exchange, university email auth, profile, logout, verification, and reset |
| `/api/events` | approved discovery, details, interactions, reviews, sync version, and stream tickets/SSE |
| `/api/favorites` | current user's favorites |
| `/api/reminders` | current user's reminders |
| `/api/flutter/going` | takes the changes of the NUmer Going list, answers with the whole list and the reminder choice |
| `/api/friends` | friend relationships, requests, invites, privacy, and attendance |
| `/api/admin` | server-authorized administration, moderation support, groups, stats, and audit logs |
| `/api/flutter/auth` | Flutter session resolution, Telegram link codes for NUmer users, and development-only standalone native auth |
| `/api/flutter/events` | approved discovery (`period=upcoming` or `past`, both without it), submissions, administrator moderation, the count of opens and registrations, and the updates stream. A refusal has a `code` beside its English `detail`, the app words it |
| `/api/telegram/add-to-group` | public add-to-group deep link, also rendered as the `/add-to-group` page |
| `/api/flutter/analytics` | authorized event analytics |
| `/health`, `/health/ready` | liveness and dependency readiness |

## Durable data ownership

PostgreSQL is the source of truth for users, roles, events, moderation, chats, dashboards, favorites, reminders, reviews, analytics, friendships, privacy, and sync jobs. Redis data is disposable support state: sessions, rate limits, caches, SSE pub/sub, staged cover bytes/tokens, and pending Telegram link codes. Telegram message IDs stored in PostgreSQL link durable application state to external Telegram messages.
