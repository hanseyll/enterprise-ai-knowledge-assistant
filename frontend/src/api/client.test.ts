import { afterEach, describe, expect, it, vi } from "vitest";
import { mockApi } from "../test/fetch";
import { ApiError, api, describeError, setToken, setUnauthorizedHandler } from "./client";

afterEach(() => {
  setToken(null);
  setUnauthorizedHandler(null);
});

describe("api client", () => {
  it("sends the bearer token and JSON body", async () => {
    const { calls } = mockApi({
      "POST /v1/query": () => ({ body: { answer: "ok" } }),
    });
    setToken("tok-123");
    await api.query("Who approves?", { mode: "hybrid", top_k: 5 });
    expect(calls[0]!.headers.Authorization).toBe("Bearer tok-123");
    expect(calls[0]!.body).toEqual({ question: "Who approves?", include_retrieved: true, mode: "hybrid", top_k: 5 });
  });

  it("raises ApiError with the server's error body", async () => {
    mockApi({
      "GET /v1/me": () => ({ status: 403, body: { error: { code: "permission_denied", message: "nope", request_id: "r1" } } }),
    });
    const err = await api.me().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 403, code: "permission_denied", message: "nope", requestId: "r1" });
  });

  it("calls the unauthorized handler on 401 when signed in", async () => {
    mockApi({ "GET /v1/me": () => ({ status: 401, body: { error: { code: "unauthenticated", message: "expired" } } }) });
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    setToken("expired-token");
    await expect(api.me()).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("explains rate limiting with the Retry-After value", async () => {
    mockApi({
      "POST /v1/query": () => ({ status: 429, headers: { "Retry-After": "17" }, body: { error: { code: "rate_limited", message: "rate limit exceeded" } } }),
    });
    const err = await api.query("q", {}).catch((e: unknown) => e);
    expect(describeError(err)).toBe("Too many requests. Try again in 17 seconds.");
  });

  it("reports a network failure clearly", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new TypeError("Failed to fetch"))));
    const err = await api.info().catch((e: unknown) => e);
    expect(err).toMatchObject({ status: 0, code: "network_error" });
  });
});
