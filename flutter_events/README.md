# Events Flutter feature

Flutter coordinator and administrator UI for creating, reviewing, and managing Student Events. It runs as a standalone development host and is designed to be mounted inside NUmer, the university superapp, which signs users in with Firebase.

## Current development state

Run the standalone host from this directory:

```sh
flutter pub get
flutter run
```

Debug builds enable the repository's standalone developer access by default. The backend must run with both settings below for native registration, login, and role switching:

```text
LOG_LEVEL=DEBUG
FLUTTER_NATIVE_AUTH_ENABLED=true
```

Disable standalone access when testing the host-session boundary:

```sh
flutter run \
  --dart-define=ENABLE_STANDALONE_DEV_ACCESS=false \
  --dart-define=API_BASE_URL=https://events.example.edu
```

`ENABLE_STANDALONE_DEV_ACCESS` is effective only in debug builds. Profile and release builds cannot activate shared test login or role switching. `TEST_USER_*` and `TEST_ADMIN_*` defines are local-development inputs and must never contain production credentials.

Release builds require an HTTPS API endpoint and keep standalone access disabled:

```sh
flutter build apk --release \
  --dart-define=API_BASE_URL=https://events.example.edu \
  --dart-define=ENABLE_STANDALONE_DEV_ACCESS=false
```

## Feature flow

```mermaid
flowchart LR
    Host["Standalone development host"] --> Session["Debug native bearer token"]
    Session --> Feature["EventsFeature"]
    Feature --> API["Flutter FastAPI routes"]
    API --> Auth["Server identity and role resolution"]
    Auth --> Events["Event and moderation services"]
    Events --> DB["PostgreSQL"]
    Events --> Redis["Redis rate limits, covers, and realtime"]
    DB --> Worker["Event synchronization worker"]
    Worker --> Telegram["Telegram pages and dashboards"]
    API --> Feature

    NUmer["NUmer host"] -. "Firebase ID token" .-> Feature
```

The client paginates approved, owned, and pending event collections, restores its session-scoped cache on restart, invalidates stale event data after mutations, and reconnects to server updates. The backend remains authoritative for roles, ownership, moderation transitions, scheduling conflicts, and visibility.

## Package boundary

`EventsFeature` in `lib/app.dart` is the embeddable feature. `EventsApp` and `lib/main.dart` are standalone-development infrastructure and must not be mounted inside another app.

The feature owns:

- event discovery, creation, moderation, and management screens
- its internal navigation and event stores
- session-scoped cache cleanup and API retry behavior

The host owns:

- authentication and token refresh
- top-level navigation and application lifecycle
- locale, theme, and release configuration

The `numer_ui` dependency comes from the NUmer repository by git tag (`numer-ui-v0.1.0`, `packages/numer_ui`); NUmer overrides it to its local path.

## NUmer integration

NUmer passes a token provider for the signed-in account and the Events API base URL, and draws the feature with its own `NumerTheme`:

```dart
EventsFeature(
  baseUrl: eventsBaseUrl,
  session: EventsHostSession(
    accountId: user.uid,
    idToken: ({bool forceRefresh = false}) async =>
        (await user.getIdToken(forceRefresh))!,
    onSessionExpired: () async => await session.handleSessionExpired() != null,
  ),
)
```

The feature awaits `idToken()` for every request and never stores the token. It calls `GET /api/flutter/auth/session`; the server verifies the token and returns the authoritative local user and role, which the feature keeps in memory. A new session with the same `accountId` only replaces the token provider; a different `accountId` clears the feature's state and bootstraps again. On HTTP 401 it calls `onSessionExpired()` once: on `true` it sends the request once more with a new token, on `false` or a second 401 it clears session-scoped private state and shows the expired screen.

The backend accepts the token only when `FIREBASE_AUTH_ENABLED=true` and `FIREBASE_PROJECT_ID` are set. See [the backend bridge reference](../backend/SUPERAPP_BRIDGE.md) for the token contract, role rule and cutover checklist.

## Verification

```sh
dart format --output=none --set-exit-if-changed lib test
flutter analyze
flutter test
flutter build apk --debug
```
