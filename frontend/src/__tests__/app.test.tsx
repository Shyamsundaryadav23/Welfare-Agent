import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppRoutes, makeQueryClient } from "@/app/App";
import { AuthProvider } from "@/app/auth";
import { ErrorState, EmptyState } from "@/components/StateViews";
import { SchemesPage } from "@/pages/SchemesPage";
import { ApiError, api, tokenStore } from "@/services/api";

const wrap = (ui: React.ReactNode, route = "/") => (
  <QueryClientProvider client={makeQueryClient()}>
    <AuthProvider><MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter></AuthProvider>
  </QueryClientProvider>
);

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("routing and auth guard", () => {
  it("redirects an anonymous visitor to the login page and reports an unreachable backend", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("down")));
    render(wrap(<AppRoutes />, "/schemes"));
    expect(await screen.findByRole("form", { name: /sign in/i })).toBeInTheDocument();
    expect(await screen.findByText(/service is temporarily unavailable/i)).toBeInTheDocument();
  });

  it("drops an invalid stored token and falls back to login", async () => {
    tokenStore.set("stale");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Not authenticated" }), { status: 401 })));
    render(wrap(<AppRoutes />, "/"));
    expect(await screen.findByRole("form", { name: /sign in/i })).toBeInTheDocument();
    expect(tokenStore.get()).toBeNull();
  });
});

describe("state views", () => {
  it("distinguishes network, server and client errors", () => {
    const { rerender } = render(<ErrorState error={new ApiError(0, "x", "network")} />);
    expect(screen.getByText("Backend unreachable")).toBeInTheDocument();
    rerender(<ErrorState error={new ApiError(500, "boom")} />);
    expect(screen.getByText("Server error")).toBeInTheDocument();
    rerender(<ErrorState error={new ApiError(403, "Insufficient permissions")} />);
    expect(screen.getByText("Insufficient permissions")).toBeInTheDocument();
  });

  it("renders an empty state", () => {
    render(<EmptyState title="Nothing here" hint="Try again" />);
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
  });
});

describe("SchemesPage states", () => {
  const stats = { total: 0, by_review_status: {}, by_level: {}, by_data_origin: {}, by_category: { Agriculture: 1 }, structured_rule_count: 0 };

  it("shows the empty state when no schemes match", async () => {
    vi.spyOn(api, "schemes").mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 });
    vi.spyOn(api, "schemeStats").mockResolvedValue(stats);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("no health")));
    render(wrap(<SchemesPage />));
    expect(await screen.findByText("No schemes match these filters")).toBeInTheDocument();
  });

  it("shows a server error state with retry", async () => {
    vi.spyOn(api, "schemes").mockRejectedValue(new ApiError(500, "The server hit an error. Please try again."));
    vi.spyOn(api, "schemeStats").mockResolvedValue(stats);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("no health")));
    render(wrap(<SchemesPage />));
    expect(await screen.findByText("Server error", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument();
  });

  it("does not expose the selected research cohort filter to a citizen or anonymous visitor", async () => {
    vi.spyOn(api, "schemes").mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 });
    vi.spyOn(api, "schemeStats").mockResolvedValue(stats);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("no health")));
    render(wrap(<SchemesPage />));
    await screen.findByText("No schemes match these filters");
    expect(screen.queryByRole("checkbox", { name: /selected 50 research schemes/i })).not.toBeInTheDocument();
  });

  it("lists schemes with review-status labels", async () => {
    vi.spyOn(api, "schemes").mockResolvedValue({
      items: [{ scheme_code: "MYS-x", name: "Test Scheme", government_level: "central", state: null, category: "Agriculture",
        categories: ["Agriculture"], applicability: "", tags: [], data_origin: "myscheme_import", review_status: "candidate" }],
      total: 1, page: 1, page_size: 20,
    });
    vi.spyOn(api, "schemeStats").mockResolvedValue(stats);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("no health")));
    render(wrap(<SchemesPage />));
    expect(await screen.findByText("Test Scheme")).toBeInTheDocument();
    expect(within(screen.getByRole("listitem")).getByText("Candidate (unverified)")).toBeInTheDocument();
  });
});
