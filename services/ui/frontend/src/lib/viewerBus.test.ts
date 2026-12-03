// Copyright Advanced Micro Devices, Inc.
// SPDX-License-Identifier: MIT

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ViewerRequest } from "./viewerBus";

/** A fresh bus per test: it keeps its listeners and the waiting request in module state. */
let bus: typeof import("./viewerBus");
beforeEach(async () => {
  vi.resetModules();
  bus = await import("./viewerBus");
});

const POCKET: ViewerRequest = { path: "jobs/abc/mol_3_model_0.pdb", action: { kind: "pocket", radius: 5 } };
const flush = () => new Promise<void>((resolve) => queueMicrotask(resolve));

describe("viewerBus", () => {
  it("keeps a request made before the viewer mounted for the first viewer, once", async () => {
    const opened: ViewerRequest[] = [];
    bus.onOpenRequest((request) => opened.push(request));

    bus.sendToViewer(POCKET);
    // The app is told at once, so it can bring the viewer up.
    expect(opened).toEqual([POCKET]);

    const first = vi.fn();
    bus.onViewerRequest(first);
    expect(first).not.toHaveBeenCalled();
    await flush();
    expect(first).toHaveBeenCalledExactlyOnceWith(POCKET);

    const second = vi.fn();
    bus.onViewerRequest(second);
    await flush();
    expect(second).not.toHaveBeenCalled();
  });

  it("hands requests straight to mounted viewers, and waits again once they are gone", async () => {
    const viewer = vi.fn();
    const unmount = bus.onViewerRequest(viewer);
    bus.sendToViewer(POCKET);
    expect(viewer).toHaveBeenCalledExactlyOnceWith(POCKET);

    unmount();
    const later: ViewerRequest = { ref: "3MXF" };
    bus.sendToViewer(later);
    expect(viewer).toHaveBeenCalledTimes(1);

    const remounted = vi.fn();
    bus.onViewerRequest(remounted);
    await flush();
    expect(remounted).toHaveBeenCalledExactlyOnceWith(later);
  });
});
