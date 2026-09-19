import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusPill } from "./StatusPill";

describe("StatusPill", () => {
  it("渲染子文本", () => {
    render(<StatusPill tone="green">已完成</StatusPill>);
    expect(screen.getByText("已完成")).toBeTruthy();
  });

  it("默认渲染状态点", () => {
    const { container } = render(<StatusPill tone="red">失败</StatusPill>);
    expect(container.querySelectorAll("span > span").length).toBe(1);
  });

  it("dot=false 时不渲染状态点", () => {
    const { container } = render(
      <StatusPill tone="neutral" dot={false}>
        未知
      </StatusPill>,
    );
    expect(container.querySelectorAll("span > span").length).toBe(0);
  });
});
