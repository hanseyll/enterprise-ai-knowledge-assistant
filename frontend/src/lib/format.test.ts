import { describe, expect, it } from "vitest";
import { formatBytes, formatCost, formatMs, initials, pages } from "./format";

describe("format helpers", () => {
  it("formats sizes", () => {
    expect(formatBytes(907)).toBe("907 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(3 * 1024 * 1024)).toBe("3.0 MB");
  });

  it("formats latency", () => {
    expect(formatMs(undefined)).toBe("–");
    expect(formatMs(7.4)).toBe("7 ms");
    expect(formatMs(1530)).toBe("1.53 s");
  });

  it("keeps small costs readable", () => {
    expect(formatCost(0)).toBe("$0");
    expect(formatCost(0.00081)).toBe("$0.00081");
    expect(formatCost(0.1234567)).toBe("$0.1235");
  });

  it("formats page ranges", () => {
    expect(pages(null, null)).toBeNull();
    expect(pages(3, 3)).toBe("p. 3");
    expect(pages(3, 5)).toBe("pp. 3–5");
  });

  it("builds initials", () => {
    expect(initials("Carol Diaz")).toBe("CD");
    expect(initials("alice")).toBe("A");
  });
});
