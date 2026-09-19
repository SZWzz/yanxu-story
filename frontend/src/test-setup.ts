import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// 没开 vitest globals 时，Testing Library 的自动 cleanup 不会注册。
// 不清理的后果不是"多留一个 DOM"，而是**同一个文件里的第二次 render() 会与上一次并存**，
// screen 查询随即报 "Found multiple elements"——一个与业务无关、却会误导排查方向的失败。
afterEach(cleanup);
