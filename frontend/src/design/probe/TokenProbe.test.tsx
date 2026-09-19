import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import TokenProbe from "./TokenProbe";

describe("TokenProbe", () => {
  it("保留 Token 驱动的类名", () => {
    const { container } = render(<TokenProbe />);
    const node = container.querySelector("[data-token-probe='true']");
    expect(node).not.toBeNull();
    for (const cls of ["rounded-window", "bg-ink", "text-ink-3", "shadow-overlay"]) {
      expect(node?.className, `缺少 ${cls}`).toContain(cls);
    }
  });
});
