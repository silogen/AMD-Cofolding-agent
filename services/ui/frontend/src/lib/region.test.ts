// Copyright Advanced Micro Devices, Inc.
// SPDX-License-Identifier: MIT

import { afterEach, describe, expect, it, vi } from "vitest";
import { rcsbCifUrl, sharedPath, sharedRcsbCif, sliceRegion } from "./region";

afterEach(() => vi.unstubAllGlobals());

const REFERENCE = "MRPSGTAGAALLALLAALCPASRALEEKKVCQGTSNKLTQLGTFEDHFLSLQRMFNNCEVVLGNLEITYVQ";

describe("sliceRegion", () => {
  it("cuts UniProt residues, both ends included", () => {
    expect(sliceRegion(REFERENCE, 1, 10)).toEqual({ sequence: "MRPSGTAGAA" });
    expect(sliceRegion(REFERENCE, 61, REFERENCE.length)).toEqual({ sequence: REFERENCE.slice(60) });
  });

  it("rejects ranges outside the sequence, reversed, too short or not whole", () => {
    expect(sliceRegion(REFERENCE, 0, 20)).toEqual({ error: `Residues run from 1 to ${REFERENCE.length}.` });
    expect(sliceRegion(REFERENCE, 5, REFERENCE.length + 1)).toHaveProperty("error");
    expect(sliceRegion(REFERENCE, 30, 20)).toEqual({ error: "The first residue comes after the last." });
    expect(sliceRegion(REFERENCE, 1, 9)).toEqual({ error: "At least 10 residues." });
    expect(sliceRegion(REFERENCE, 1.5, 20)).toHaveProperty("error");
    expect(sliceRegion(REFERENCE, Number(""), 20)).toHaveProperty("error");
  });
});

describe("sharedRcsbCif", () => {
  const stored = (name: string) => Response.json({ path: `/shared/uploads/new/${name}`, url: `/api/artifacts/uploads/new/${name}`, name, size: 9 });

  it("has the gateway keep a copy on the shared volume", async () => {
    const fetch = vi.fn(async (url: string) => (url === "/api/uploads/rcsb" ? stored("1M17.cif") : new Response("data_1M17")));
    vi.stubGlobal("fetch", fetch);
    await expect(sharedRcsbCif(" 1m17 ", "new")).resolves.toEqual({ path: "uploads/new/1M17.cif", text: "data_1M17" });
    expect(fetch).toHaveBeenLastCalledWith("/api/artifacts/uploads/new/1M17.cif");
    expect(fetch).not.toHaveBeenCalledWith(rcsbCifUrl("1M17"));
  });

  it("uploads what the browser fetched when the gateway cannot reach RCSB", async () => {
    const fetch = vi.fn(async (url: string) => {
      if (url === "/api/uploads/rcsb") return Response.json({ detail: "RCSB unreachable" }, { status: 502 });
      if (url.startsWith("/api/uploads?")) return stored("1M17.cif");
      return new Response("data_1M17");
    });
    vi.stubGlobal("fetch", fetch);
    await expect(sharedRcsbCif("1M17", "s 1")).resolves.toEqual({ path: "uploads/new/1M17.cif", text: "data_1M17" });
    expect(fetch).toHaveBeenCalledWith(rcsbCifUrl("1M17"));
    expect(fetch.mock.calls.at(-1)?.[0]).toBe("/api/uploads?session=s+1&name=1M17.cif");
  });

  it("says when the entry does not exist", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 404 })));
    await expect(sharedRcsbCif("9ZZZ", "new")).rejects.toThrow("9ZZZ is not in the PDB.");
    await expect(sharedRcsbCif("hello", "new")).rejects.toThrow("not a PDB id");
  });
});

describe("sharedPath", () => {
  it("reads the path from the artifact URL", () => {
    expect(sharedPath({ path: "/shared/uploads/a b/x.cif", url: "/api/artifacts/uploads/a%20b/x.cif", name: "x.cif", size: 1 })).toBe("uploads/a b/x.cif");
  });
});
