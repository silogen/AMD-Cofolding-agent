// Copyright Advanced Micro Devices, Inc.
// SPDX-License-Identifier: MIT

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { StructurePanel } from "../types/api";
import type { Artifacts } from "./artifacts";

const store = new Map<string, string>();
vi.stubGlobal("localStorage", {
  getItem: (k: string) => store.get(k) ?? null,
  setItem: (k: string, v: string) => void store.set(k, v),
  removeItem: (k: string) => void store.delete(k),
});

/** A fresh module is a page reload: it starts from localStorage, not its in-memory cache. */
const reload = async () => {
  vi.resetModules();
  return import("./userStructures");
};

const panel = (path: string): StructurePanel => ({ kind: "structure", tool: "upload", name: path.split("/").pop() ?? path, path, url: `/api/artifacts/${path}`, format: "pdb" });
const SESSION = "s-20261124-000000-abcdef";

beforeEach(() => store.clear());

describe("userStructures", () => {
  it("keeps a conversation's structures newest first, without the same file twice, across a reload", async () => {
    const page = await reload();
    page.addUserStructure(SESSION, panel("uploads/s/3MXF.pdb"));
    page.addUserStructure(SESSION, panel("uploads/s/pocket.pdb"), "rcsb");
    // The same file under a longer path moves back to the top rather than being listed again.
    page.addUserStructure(SESSION, panel("/shared/uploads/s/3MXF.pdb"));

    const saved = JSON.parse(store.get(`cofold.structures:${SESSION}`) ?? "[]") as { item: StructurePanel; tool: string }[];
    expect(saved.map(({ item, tool }) => [item.path, tool])).toEqual([
      ["/shared/uploads/s/3MXF.pdb", "upload"],
      ["uploads/s/pocket.pdb", "rcsb"],
    ]);
    expect(store.has("cofold.structures:other")).toBe(false);

    const after = await reload();
    // The conversation already shows 3MXF (a tool returned it), so only the pocket is added after it.
    const artifacts = { structures: [{ item: panel("uploads/s/3MXF.pdb"), tool: "fetch_structure", at: 0 }] } as unknown as Artifacts;
    const merged = after.withUserStructures(artifacts, saved.map((s) => ({ ...s, at: 1 })));
    expect(merged.structures.map(({ item, tool }) => [item.path, tool])).toEqual([
      ["uploads/s/3MXF.pdb", "fetch_structure"],
      ["uploads/s/pocket.pdb", "rcsb"],
    ]);
    expect(after.withUserStructures(artifacts, [])).toBe(artifacts);
  });

  it("starts empty when what was stored cannot be read", async () => {
    store.set(`cofold.structures:${SESSION}`, "{not json");
    const page = await reload();
    page.addUserStructure(SESSION, panel("uploads/s/3MXF.pdb"));
    expect(JSON.parse(store.get(`cofold.structures:${SESSION}`) ?? "[]")).toHaveLength(1);
  });
});
