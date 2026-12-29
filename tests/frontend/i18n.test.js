import { beforeEach, describe, expect, it, vi } from "vitest";

async function loadModules() {
  vi.resetModules();
  const stateModule = await import("../../frontend/static/js/state.js?v=20261229-numer-v1");
  const i18nModule = await import("../../frontend/static/js/i18n.js?v=20261229-numer-v1");
  return { ...stateModule, ...i18nModule };
}

describe("frontend i18n", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("returns localized labels with english fallback", async () => {
    const { setLang, t } = await loadModules();

    setLang("ru");

    expect(t("events")).toBe("События");
    expect(t("unknown_key")).toBe("unknown_key");
  });

  it.each(["en", "ru", "kk"])("localizes the link prompt in %s", async lang => {
    const { setLang, t } = await loadModules();
    setLang(lang);
    const { renderAuthSection } = await import("../../frontend/static/js/views/ratings.js?v=20261229-numer-v1");
    document.body.innerHTML = renderAuthSection();
    expect(document.querySelectorAll("button")).toHaveLength(1);
    expect(document.querySelector("button").textContent).toBe(t("linkNumer"));
    expect(t("linkNumer")).toContain("NUmer");
    expect(document.querySelector("form, input")).toBeNull();
  });

  it("formats category labels and reminder offsets", async () => {
    const { categoryLabel, formatReminderOffset, setLang } = await loadModules();

    setLang("en");

    expect(categoryLabel("computer science")).toBe("Computer Science");
    expect(categoryLabel("new-category")).toBe("New-Category");
    expect(formatReminderOffset(1500)).toBe("1d 1h");
    expect(formatReminderOffset(0)).toBe("0m");
  });
});
