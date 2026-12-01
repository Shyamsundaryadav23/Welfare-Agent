import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, UNAUTHORIZED_EVENT, api, tokenStore } from "@/services/api";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("sends the bearer token and serialises query params, skipping empty ones", async () => {
    tokenStore.set("tok123");
    const fetchMock = vi.fn().mockResolvedValue(json(200, { items: [], total: 0, page: 1, page_size: 20 }));
    vi.stubGlobal("fetch", fetchMock);
    await api.schemes({ q: "a b", level: "", page: 2 });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/schemes?q=a+b&page=2");
    expect((init.headers as Headers).get("Authorization")).toBe("Bearer tok123");
  });

  it("maps a network failure to a clear 'network' ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("failed")));
    await expect(api.health()).rejects.toMatchObject({ kind: "network", status: 0 });
  });

  it("flattens FastAPI validation errors into one message", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(422, { detail: [{ msg: "bad email" }, { msg: "short" }] })));
    await expect(api.login("x", "y")).rejects.toThrow("bad email; short");
  });

  it("reads structured engine errors ({message, errors[]})", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(422, { detail: { message: "Event validation failed", errors: [{ code: "INVALID_TYPE", message: "age: expected a number" }] } })));
    await expect(api.health()).rejects.toThrow("Event validation failed: age: expected a number");
  });

  it("uses a generic message for 5xx without leaking server detail", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>stacktrace</html>", { status: 500 })));
    const err = (await api.health().then(() => null, (e: unknown) => e)) as ApiError;
    expect(err.status).toBe(500);
    expect(err.message).not.toContain("stacktrace");
  });

  it("clears the token and signals on 401 for an authenticated request", async () => {
    tokenStore.set("expired");
    const onUnauth = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauth);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(401, { detail: "Not authenticated" })));
    await expect(api.me()).rejects.toMatchObject({ status: 401 });
    expect(tokenStore.get()).toBeNull();
    expect(onUnauth).toHaveBeenCalledTimes(1);
    window.removeEventListener(UNAUTHORIZED_EVENT, onUnauth);
  });

  it("does not treat a failed LOGIN (no token yet) as an expired session", async () => {
    const onUnauth = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauth);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(401, { detail: "Invalid email or password" })));
    await expect(api.login("a@b.co", "x")).rejects.toThrow("Invalid email or password");
    expect(onUnauth).not.toHaveBeenCalled();
    window.removeEventListener(UNAUTHORIZED_EVENT, onUnauth);
  });
});
