import { describe, expect, it, vi } from "vitest";

async function loadTelegram() {
  vi.resetModules();
  return import("../../frontend/static/js/telegram.js?v=20261229-numer-v1");
}

describe("frontend telegram helpers", () => {
  it("accepts supported event and invite start payloads", async () => {
    const { sanitizeStartPayload } = await loadTelegram();

    expect(sanitizeStartPayload(" event_123e4567-e89b-12d3-a456-426614174000 ")).toBe("event_123e4567-e89b-12d3-a456-426614174000");
    expect(sanitizeStartPayload(`invite_${"a".repeat(32)}`)).toBe(`invite_${"a".repeat(32)}`);
  });

  it("rejects unsafe start payloads", async () => {
    const { sanitizeStartPayload } = await loadTelegram();

    expect(sanitizeStartPayload("event_not-a-uuid")).toBe("");
    expect(sanitizeStartPayload("invite_short")).toBe("");
    expect(sanitizeStartPayload("javascript:alert(1)")).toBe("");
  });
});

it("opens a personal offer, refreshes the profile on return and confirms unlinking", async () => {
  vi.resetModules();
  window.history.replaceState({}, "", "/#profile");
  document.body.innerHTML = '<div id="app"></div>';
  vi.stubGlobal("scrollTo", vi.fn());
  const callbacks = {};
  const openLink = vi.fn();
  window.Telegram = { WebApp: {
    initData: "signed",
    ready: vi.fn(),
    onEvent: (event, handler) => { callbacks[event] = handler; },
    openLink,
  } };
  const url = "https://events.example/numer/aaaaaaaaaaaaaaaaaaaaaa";
  let linked = false;
  let offline = false;
  const fetchMock = vi.fn(async (path, options) => {
    if (offline && path === "/api/auth/session") throw new Error("offline");
    const user = { id: 5, is_verified: linked, nickname: "student", email: linked ? "student@nu.edu.kz" : null };
    let value = [];
    if (path === "/api/auth/session") value = { token: "token", user };
    if (path === "/api/auth/profile") value = { ...user, history: [] };
    if (path === "/api/auth/numer-link") {
      if (options.method === "DELETE") linked = false;
      value = { url, expires_in: 600 };
    }
    if (path.startsWith("/api/friends/invites/")) {
      value = linked
        ? { state: "ready", inviter: { nickname: "Dana", relationship_status: "none" } }
        : { state: "requires_verification" };
    }
    if (path === "/api/friends") value = { friends: [], total: 0 };
    if (path === "/api/friends/requests") value = { incoming: [], outgoing: [] };
    return { ok: true, json: async () => value };
  });
  vi.stubGlobal("fetch", fetchMock);
  const { boot } = await import("../../frontend/static/js/router.js?v=20261229-numer-v1");
  await boot();
  const button = action => document.querySelector(`[data-action="${action}"]`);
  await vi.waitFor(() => expect(button("link-numer")).toBeTruthy());
  button("link-numer").click();
  await vi.waitFor(() => expect(openLink).toHaveBeenCalledWith(url));
  expect(fetchMock).toHaveBeenCalledWith("/api/auth/numer-link", expect.objectContaining({
    method: "POST",
    headers: expect.objectContaining({ Authorization: "Bearer token", "X-Telegram-Init-Data": "signed" }),
  }));
  linked = true;
  await callbacks.activated();
  expect(document.body.textContent).toContain("NUmer · student@nu.edu.kz");
  button("unlink-numer").click();
  expect(fetchMock.mock.calls.some(([, options]) => options.method === "DELETE")).toBe(false);
  offline = true;
  document.querySelector("[data-confirm-ok]").click();
  await vi.waitFor(() => expect(button("link-numer")).toBeTruthy());
  expect(linked).toBe(false);
  expect(document.body.textContent).not.toContain("student@nu.edu.kz");
  offline = false;
  window.location.hash = "#/friends/invite/" + "a".repeat(32);
  await vi.waitFor(() => expect(document.querySelector(".friend-invite-card [data-action='link-numer']")).toBeTruthy());
  expect(document.querySelector("[data-send-invite-request]")).toBeNull();
  linked = true;
  document.dispatchEvent(new Event("visibilitychange"));
  await vi.waitFor(() => expect(document.querySelector("[data-send-invite-request]")).toBeTruthy());
  expect(button("link-numer")).toBeNull();
});
