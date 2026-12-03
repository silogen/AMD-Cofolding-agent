// @vitest-environment jsdom
// Copyright Advanced Micro Devices, Inc.
// SPDX-License-Identifier: MIT

import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { callTool } from "../../lib/api";
import type { Ttp } from "../../lib/ttp";
import { TtpBuilder } from "./TtpBuilder";

vi.mock("../../lib/api", async (importOriginal) => ({ ...(await importOriginal<typeof import("../../lib/api")>()), callTool: vi.fn() }));

const STORED: Ttp = {
  id: "brd4-lead",
  name: "BRD4 lead optimisation",
  version: 3,
  target: { protein_sequence: "MSAKAEQLLHAVEGNNKSVRQLLKA" },
  scoring: {
    aggregation: "geometric_mean",
    objectives: [
      {
        name: "MW",
        type: "native",
        component: "MolecularWeight",
        weight: 1,
        transform: { type: "double_sigmoid", low: 200, high: 500, coef_div: 500, coef_si: 20, coef_se: 20 },
      },
    ],
  },
};

const tool = vi.mocked(callTool);
let releaseList: (ttps: unknown) => void = () => undefined;

beforeEach(() => {
  localStorage.clear();
  tool.mockImplementation(async (name: string, args?: Record<string, unknown>) => {
    if (name === "list_ttps") return new Promise((resolve) => (releaseList = (ttps) => resolve({ result: ttps } as never)));
    if (name === "create_ttp") return { result: { status: "created", id: (args?.ttp as Ttp).id, name: (args?.ttp as Ttp).name } } as never;
    return { result: [] } as never;
  });
});

afterEach(() => {
  cleanup();
  tool.mockReset();
});

describe("TtpBuilder", () => {
  it("gives a duplicate the first free id once the stored TTPs have loaded", async () => {
    const onCreated = vi.fn();
    render(<TtpBuilder initial={STORED} onClose={() => undefined} onCreated={onCreated} />);
    expect(screen.getByRole("dialog").textContent).toContain("copy of BRD4 lead optimisation");

    // The list of stored TTPs arrives after the form opened, with the plain copy id already taken.
    await act(async () =>
      releaseList([
        { id: "brd4-lead", name: "BRD4 lead optimisation", version: 3 },
        { id: "brd4-lead-copy", name: "BRD4 lead optimisation (copy)", version: 1 },
      ]),
    );
    fireEvent.click(screen.getByRole("button", { name: "Create TTP" }));

    await waitFor(() => expect(onCreated).toHaveBeenCalled());
    const [, args] = tool.mock.calls.find(([name]) => name === "create_ttp")!;
    expect((args?.ttp as Ttp).id).toBe("brd4-lead-copy-2");
    expect(onCreated.mock.calls[0][0]).toEqual({ id: "brd4-lead-copy-2", name: "BRD4 lead optimisation (copy)" });
  });
});
