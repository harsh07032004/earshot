import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { mark } from "./components/Transcript";
import { TrendChart } from "./components/TrendChart";
import type { Session, Signal } from "./types";

afterEach(() => { cleanup(); sessionStorage.clear(); location.hash = ""; vi.unstubAllGlobals(); });
const signal = (label: string, quote: string): Signal => ({ kind: "churn", label, quote });

test("overlapping quotes are both marked and no text is lost", () => {
  const text = "I want to cancel and leave now";
  const parts = mark(text, [signal("a", "want to CANCEL"), signal("b", "cancel and leave"), signal("c", "not here")]);
  expect(parts.map((p) => p.text).join("")).toBe(text);
  expect(parts.find((p) => p.text === "cancel")?.signals.map((s) => s.label)).toEqual(["a", "b"]);
  expect(parts.at(-1)?.signals).toEqual([]);
});

test("the chart can be read with the keyboard and as a table", () => {
  const points = [{ day: "2026-12-01", value: 3 }, { day: "2026-12-02", value: null }];
  render(<TrendChart kind="line" name="Calls" points={points} format={String} />);
  fireEvent.keyDown(screen.getByRole("img"), { key: "ArrowRight" });
  expect(screen.getByText("1 Dec: 3")).toBeTruthy();
  fireEvent.click(screen.getByText("Show as table"));
  expect(screen.getAllByRole("row")).toHaveLength(3);
  expect(screen.getByText("no data")).toBeTruthy();
});

function server(routes: Record<string, { status?: number; body: unknown }>) {
  const calls: { path: string; auth: string | null }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    calls.push({ path, auth: new Headers(init.headers).get("authorization") });
    const r = routes[path]!;
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200 });
  });
  return calls;
}

test("signing in stores the session and loads the dashboard with the token", async () => {
  const { App } = await import("./App");
  const session: Session = { token: "t0", name: "Mina", role: "agent", tenant: "Acme" };
  const calls = server({
    "/v1/auth/login": { body: session },
    "/v1/dashboard": { body: { days: 30, totals: { conversations: 4, sentiment: -0.5, quality: 71.6, high_churn: 1 }, trend: [], leaderboard: [], signals: [] } },
  });
  render(<App />);
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@b.c" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "x" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByText("25% of conversations")).toBeTruthy();
  expect(screen.getByText("−0.50")).toBeTruthy();
  expect(calls.find((c) => c.path === "/v1/dashboard")?.auth).toBe("Bearer t0");
  expect(screen.queryByText("Add")).toBeNull(); // agents cannot upload
});

test("a failed login shows the server's message", async () => {
  const { App } = await import("./App");
  server({ "/v1/auth/login": { status: 401, body: { detail: "Wrong email or password" } } });
  render(<App />);
  fireEvent.submit(screen.getByRole("button", { name: "Sign in" }).closest("form")!);
  expect((await screen.findByRole("alert")).textContent).toBe("Wrong email or password");
});
