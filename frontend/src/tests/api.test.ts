import { describe, expect, it } from "vitest";
import { formatBytes } from "@/lib/api";

describe("formatBytes utility", () => {
  it("formats bytes, kilobytes, and megabytes cleanly", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(2 * 1024 * 1024)).toBe("2.00 MB");
  });
});
