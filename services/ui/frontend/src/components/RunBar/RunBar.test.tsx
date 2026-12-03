// @vitest-environment jsdom
// Copyright Advanced Micro Devices, Inc.
// SPDX-License-Identifier: MIT

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { callTool } from "../../lib/api";
import { notifyRunsChanged } from "../../lib/workbenchBus";
import { RunBar } from "./RunBar";

vi.mock("../../lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../lib/api")>()), callTool: vi.fn() }));
vi.mock("../../hooks/useSessions", () => ({
  refreshSessionList: () => undefined,
  useSessionRuns: () => ({ jobs: [{ id: "aaaa1111", launched: true }, { id: "bbbb2222", launched: true }] }),
}));
vi.mock("./useCofoldStatus", () => ({ useCofoldStatus: () => ({ status: null, at: 0, memory: { samples: [] } }) }));

const job = (id: string, ttp: string, createdAt: string) => ({
  job_id: id,
  job_type: "optimization",
  ttp_id: ttp,
  ttp_version: 1,
  state: "running",
  created_at: createdAt,
  started_at: createdAt,
  max_steps: 300,
});
const RUN_A = job("aaaa1111", "brd4-lead", "2026-11-24T10:00:00Z");
const RUN_B = job("bbbb2222", "egfr-lead", "2026-11-24T11:00:00Z");

let listed: Record<string, unknown>[] = [];
const tool = vi.mocked(callTool);

beforeEach(() => {
  listed = [RUN_A];
  tool.mockImplementation(async (name: string, args?: Record<string, unknown>) => {
    if (name === "list_jobs") return { result: listed } as never;
    if (name === "get_optimization_status") return { result: { ...listed.find((j) => j.job_id === args?.job_id), current_step: 12 } } as never;
    return { result: [] } as never;
  });
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, text: async () => "" })));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  tool.mockReset();
});

async function listAgain(jobs: Record<string, unknown>[]) {
  listed = jobs;
  await act(async () => notifyRunsChanged());
}

describe("RunBar", () => {
  it("asks to stop one run, and forgets the question once that run is no longer the one shown", async () => {
    render(<RunBar sessionId="s-1" steps={[]} />);
    fireEvent.click(await screen.findByTitle("Stop the run (asks first)"));
    expect(screen.getByText("brd4-lead v1").closest("span")?.textContent).toMatch(/^Stop brd4-lead v1 at step \d+\?/);
    expect(screen.getByText("Stop run")).toBeTruthy();

    // A newer run of the conversation takes the bar: the question was about the other one.
    await listAgain([RUN_B, RUN_A]);
    await screen.findByTitle("Open egfr-lead v1 (bbbb2222) in the workbench");
    expect(screen.queryByText("Stop run")).toBeNull();

    // The first run is shown again, but nobody asked to stop it this time.
    await listAgain([RUN_A]);
    await screen.findByTitle("Open brd4-lead v1 (aaaa1111) in the workbench");
    expect(screen.queryByText("Stop run")).toBeNull();
    expect(tool.mock.calls.some(([name]) => name === "stop_optimization")).toBe(false);
  });
});
