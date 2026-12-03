// @vitest-environment jsdom
// Copyright Advanced Micro Devices, Inc.
// SPDX-License-Identifier: MIT

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { callTool } from "../../lib/api";
import { focusRun } from "../../lib/workbenchBus";
import { JobsPanel } from "./JobsPanel";

vi.mock("../../lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../lib/api")>()), callTool: vi.fn() }));
vi.mock("../../hooks/useSessions", () => ({
  refreshSessionList: () => undefined,
  useSessionRuns: () => null,
  useJobOwners: () => new Map(),
  useRunsKnown: () => false,
}));
vi.mock("../../lib/jobStructures", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../lib/jobStructures")>()),
  loadJobStructures: async () => new Map(),
}));
vi.mock("./TopCandidates", () => ({ TopCandidates: () => null }));

const STOPPED = {
  job_id: "aaaa1111",
  job_type: "optimization",
  ttp_id: "brd4-lead",
  ttp_version: 2,
  model: "/models/reinvent.prior",
  state: "stopped",
  created_at: "2026-11-24T09:00:00Z",
  max_steps: 300,
  current_step: 121,
  has_checkpoint: true,
  checkpoint_path: "/jobs/aaaa1111/checkpoint.chkpt",
};
const RUNNING = { job_id: "bbbb2222", job_type: "optimization", ttp_id: "egfr-lead", ttp_version: 1, state: "running", created_at: "2026-11-24T10:00:00Z" };

const tool = vi.mocked(callTool);

beforeEach(() => {
  tool.mockImplementation(async (name: string, args?: Record<string, unknown>) => {
    if (name === "list_jobs") return { result: [RUNNING, STOPPED] } as never;
    if (name === "get_optimization_status") return { result: args?.job_id === STOPPED.job_id ? STOPPED : RUNNING } as never;
    if (name === "run_optimization") return { result: { job_id: "cccc3333", state: "queued" } } as never;
    return { result: { error: "not in this test" } } as never;
  });
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, status: 404, text: async () => "" })));
  focusRun("aaaa1111");
});

afterEach(() => {
  cleanup();
  focusRun(null);
  vi.unstubAllGlobals();
  tool.mockReset();
});

describe("JobsPanel", () => {
  it("continues a stopped run next to a running one by queueing it, never by stopping the other", async () => {
    render(<JobsPanel theme="dark" onAsk={() => undefined} />);
    fireEvent.click(await screen.findByRole("button", { name: /Continue/ }));

    const offer = await screen.findByRole("group", { name: "Continue the run" });
    await waitFor(() => expect(offer.textContent).toContain("waits for a free slot if all are busy"));
    expect(offer.textContent).not.toMatch(/stop/i);

    fireEvent.click(screen.getByRole("button", { name: "Continue run" }));
    await waitFor(() => expect(tool.mock.calls.some(([name]) => name === "run_optimization")).toBe(true));
    const [, args] = tool.mock.calls.find(([name]) => name === "run_optimization")!;
    expect(args).toMatchObject({ ttp_id: "brd4-lead", resume_from: "/jobs/aaaa1111/checkpoint.chkpt", model: "/models/reinvent.prior" });
    expect(tool.mock.calls.some(([name]) => name === "stop_optimization")).toBe(false);
  });
});
