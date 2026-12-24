import { describe, expect, it } from "vitest";
import { API_BASE, formatBytes, parseSseFrames } from "@/lib/api";

describe("frontend API utilities", () => {
  it("uses same-origin API base path", () => {
    expect(API_BASE).toBe("/api/v1");
  });

  it("formats bytes, kilobytes, and megabytes cleanly", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(2 * 1024 * 1024)).toBe("2.00 MB");
  });

  it("parses complete SSE frames and retains partial trailing buffers", () => {
    const raw =
      'data: {"type":"stage","stage":"retrieving"}\n\n' +
      'data: {"type":"final","payload":{"answer":"ok"}}\n\n' +
      'data: {"type":"stage","stage":"pen';
    const { frames, rest } = parseSseFrames(raw);
    expect(frames).toHaveLength(2);
    expect(frames[0].type).toBe("stage");
    expect(frames[1].type).toBe("final");
    expect(rest).toContain("pending".slice(0, 3));
  });

  it("skips malformed JSON frames cleanly without throwing", () => {
    const raw = 'data: {not-valid-json}\n\ndata: {"type":"error","error":"boom"}\n\n';
    const { frames } = parseSseFrames(raw);
    expect(frames).toEqual([{ type: "error", error: "boom" }]);
  });
});
