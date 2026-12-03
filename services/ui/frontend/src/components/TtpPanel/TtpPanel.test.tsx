// @vitest-environment jsdom
// Copyright Advanced Micro Devices, Inc.
// SPDX-License-Identifier: MIT

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { callTool } from "../../lib/api";
import { draftKey, type Objective, type Ttp } from "../../lib/ttp";
import { TtpPanel } from "./TtpPanel";

vi.mock("../../lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../lib/api")>()), callTool: vi.fn() }));

const SESSION = "s-20261124-000000-abcdef";
const objective = (name: string, component: string, weight: number): Objective => ({
  name,
  type: "native",
  component,
  weight,
  transform: { type: "double_sigmoid", low: 200, high: 500, coef_div: 500, coef_si: 20, coef_se: 20 },
});
const version = (v: number, qed: number, mw: number): Ttp => ({
  id: "brd4-lead",
  name: "BRD4 lead optimisation",
  version: v,
  target: { protein_sequence: "MSAKAEQLLHAVEGNNKSVRQLLKA" },
  scoring: { aggregation: "geometric_mean", objectives: [objective("QED", "QED", qed), objective("MW", "MolecularWeight", mw)] },
});
const V1 = version(1, 1, 0.5);
// Someone else saved v2, changing QED, while this browser kept an edit of MW made on v1.
const V2 = version(2, 2, 0.5);
const MY_EDIT = version(1, 1, 0.9);

const tool = vi.mocked(callTool);
const footerButton = (name: RegExp | string) => screen.getByRole("button", { name }) as HTMLButtonElement;

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem(draftKey(SESSION), JSON.stringify({ base: V1, draft: MY_EDIT, savedAt: 1 }));
  tool.mockImplementation(async (name: string, args?: Record<string, unknown>) => {
    if (name === "list_ttps") return { result: [{ id: "brd4-lead", name: "BRD4 lead optimisation", version: 2 }] } as never;
    if (name === "get_ttp") return { result: V2 } as never;
    if (name === "update_ttp") return { result: { status: "updated", ttp: { ...V2, ...(args?.updates as object), version: 3 } } } as never;
    return { result: [] } as never;
  });
});

afterEach(() => {
  cleanup();
  tool.mockReset();
});

describe("TtpPanel", () => {
  it("holds back an edit of an older version until it is carried onto the new one", async () => {
    render(<TtpPanel sessionId={SESSION} onAsk={() => undefined} />);

    await screen.findByText(/The stored TTP moved to v2 since you started editing v1\./);
    expect(footerButton("Save as v3").disabled).toBe(true);
    expect(footerButton("Apply").disabled).toBe(true);

    fireEvent.click(footerButton("Keep my edits on v2"));
    expect(screen.queryByText(/The stored TTP moved to v2/)).toBeNull();
    expect(footerButton("Save as v3").disabled).toBe(false);
    expect(footerButton("Apply").disabled).toBe(false);
    expect(JSON.parse(localStorage.getItem(draftKey(SESSION)) ?? "null").base.version).toBe(2);

    fireEvent.click(footerButton("Save as v3"));
    await waitFor(() => expect(tool.mock.calls.some(([name]) => name === "update_ttp")).toBe(true));
    const [, args] = tool.mock.calls.find(([name]) => name === "update_ttp")!;
    // The other person's QED weight is kept; only the MW edit is applied on top.
    expect(args).toEqual({ ttp_id: "brd4-lead", updates: { scoring: version(2, 2, 0.9).scoring } });
  });
});
