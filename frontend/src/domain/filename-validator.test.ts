import { describe, expect, it } from "vitest";
import { FORBIDDEN_CHARS_DISPLAY, validateFilename, validatePath, validationErrorMessageKey, type ValidationError } from "./filename-validator";

describe("validateFilename", () => {
  it("空值/纯空白为 empty", () => {
    expect(validateFilename("")).toEqual({ valid: false, error: "empty" });
    expect(validateFilename("   ")).toEqual({ valid: false, error: "empty" });
  });

  it("禁用字符表与旧版逐字一致", () => {
    expect(FORBIDDEN_CHARS_DISPLAY).toBe('\\ / : * ? " < > |');
    for (const char of ['\\', '/', ':', '*', '?', '"', '<', '>', '|']) {
      expect(validateFilename(`a${char}b`)).toMatchObject({ valid: false, error: "forbidden_chars" });
    }
    expect(validateFilename("a\u0000b")).toMatchObject({ valid: false, error: "forbidden_chars" });
  });

  it("Windows 保留名（大小写不敏感）与结尾点被拒", () => {
    expect(validateFilename("CON")).toMatchObject({ valid: false, error: "reserved_name" });
    expect(validateFilename("com1.txt")).toMatchObject({ valid: false, error: "reserved_name" });
    expect(validateFilename("a.")).toMatchObject({ valid: false, error: "trailing_dot_space" });
    expect(validateFilename(".")).toMatchObject({ valid: false, error: "invalid_dot" });
  });

  /**
   * **结尾空格不会被拒——任务书这里写错了，以冻结的旧版为准。**
   *
   * 任务书的用例里写着 `validateFilename("a ")` 应当是 `trailing_dot_space`。它**不成立**：
   * 旧版（`app.js:140-143`）先 `trim()`，`trimmed` 按定义不含首尾空白，因此
   * `app.js:164` 那条 `trimmed.endsWith(' ')` 分支**永远不可达**——旧版的实际返回值是
   * 「合法 + 去掉空格后的名字」。实测（把冻结的 `app.js:119-202` 原文取出求值）：
   *
   *   "a "  => {"valid":true,"sanitized":"a"}
   *   "a  " => {"valid":true,"sanitized":"a"}
   *   "a\t" => {"valid":true,"sanitized":"a"}
   *
   * 所以照任务书写断言就等于**要求新版偏离旧版**：用户输入 "开篇 " 时旧版创建一个名为
   * "开篇" 的文档，新版会弹一条 `trailing_dot_space` 并拒绝创建。这条差异在 oracle 里
   * 表现为「旧版建成了、新版没建」，属于用户可见的行为回归，不是测试问题。
   *
   * 处置：搬运保持逐字（那条不可达的分支**保留**，因为「不可达」是 `trim()` 的性质、
   * 不是我们可以裁掉的代码——改动它会让函数与旧版不再逐字对应），断言改为钉住真实语义。
   */
  it("结尾空格被 trim 掉后合法（旧版那条 endsWith(' ') 分支因 trim 而不可达）", () => {
    expect(validateFilename("a ")).toEqual({ valid: true, sanitized: "a" });
    expect(validateFilename("a\t")).toEqual({ valid: true, sanitized: "a" });
    // 结尾**点**仍然被拒：点不是空白字符，`trim()` 不会去掉它。
    expect(validateFilename("a.")).toMatchObject({ valid: false, error: "trailing_dot_space" });
  });

  it("合法名返回 trim 后的 sanitized", () => {
    expect(validateFilename("  开篇  ")).toEqual({ valid: true, sanitized: "开篇" });
    expect(validateFilename(".hidden")).toEqual({ valid: true, sanitized: ".hidden" });
  });

  // 补：旧版 `validateFilename` 的 forbidden_chars 分支同时回带展示用的字符表
  // （`app.js:148-151` 的 `forbiddenChars: FORBIDDEN_CHARS_DISPLAY`）。少了它，
  // `validation.forbidden_chars` 的 `{{chars}}` 占位符就没有值可填。
  it("禁用字符错误回带展示字符表", () => {
    expect(validateFilename("a:b")).toEqual({
      valid: false,
      error: "forbidden_chars",
      forbiddenChars: '\\ / : * ? " < > |',
    });
  });

  // 补：控制字符之外，旧版的 A-Z 区间是**大小写不敏感**的（`/i`）。写成大写敏感时
  // `con`/`lpt3` 会被放行——而 Windows 上它们同样无法创建。
  it("保留名大小写不敏感", () => {
    expect(validateFilename("con")).toMatchObject({ valid: false, error: "reserved_name" });
    expect(validateFilename("Lpt3.md")).toMatchObject({ valid: false, error: "reserved_name" });
    // 只有「保留名 + (点或结尾)」才命中：`CONSOLE` 是合法名字。
    expect(validateFilename("CONSOLE")).toMatchObject({ valid: true });
  });

  // 补：判定顺序是旧版可观察的语义。`a:b.` 同时命中禁用字符与结尾点，
  // 旧版先查禁用字符，因此错误码必须是 forbidden_chars。
  it("判定顺序与旧版一致：禁用字符先于结尾点", () => {
    expect(validateFilename("a:b.")).toMatchObject({ valid: false, error: "forbidden_chars" });
    expect(validateFilename("CON.")).toMatchObject({ valid: false, error: "reserved_name" });
  });
});

describe("validatePath", () => {
  it("允许斜杠，逐段校验并丢掉空段", () => {
    expect(validatePath("第一卷//第一幕/")).toEqual({ valid: true, sanitized: "第一卷/第一幕" });
    expect(validatePath("第一卷/:bad")).toMatchObject({ valid: false, error: "forbidden_chars" });
    expect(validatePath("///")).toEqual({ valid: false, error: "empty" });
  });

  // 补：段级错误必须**原样**冒泡（而不是折成泛化的 empty），否则
  // `validation.reserved_name` 这类具体文案永远显示不出来。
  it("段级错误原样冒泡", () => {
    expect(validatePath("a/CON")).toMatchObject({ valid: false, error: "reserved_name" });
    expect(validatePath("a/.")).toMatchObject({ valid: false, error: "invalid_dot" });
    expect(validatePath("a/b ")).toEqual({ valid: true, sanitized: "a/b" });
  });
});

describe("validationErrorMessageKey", () => {
  it("错误码映射到 i18n key，笔记与文件夹的空名文案不同", () => {
    expect(validationErrorMessageKey({ valid: false, error: "empty" }, "note")).toBe("notes.empty_name");
    expect(validationErrorMessageKey({ valid: false, error: "empty" }, "folder")).toBe("folders.invalid_name");
    expect(validationErrorMessageKey({ valid: false, error: "forbidden_chars" }, "note")).toBe("validation.forbidden_chars");
    expect(validationErrorMessageKey({ valid: false, error: "reserved_name" }, "note")).toBe("validation.reserved_name");
    expect(validationErrorMessageKey({ valid: false, error: "invalid_dot" }, "note")).toBe("validation.invalid_dot");
    expect(validationErrorMessageKey({ valid: false, error: "trailing_dot_space" }, "note")).toBe("validation.trailing_dot_space");
    // `default` 是**防御性**分支：`ValidationError` 是封闭联合，这个错误码目前构造不出来。
    // 保留它是因为错误码将来增档（例如「名称过长」）时不能落到「没有文案」上——
    // 那会渲染出一个空的错误槽，比泛化文案更糟。这里的断言用断言式转型表达「模拟未知码」。
    expect(
      validationErrorMessageKey({ valid: false, error: "unknown" as ValidationError }, "folder"),
    ).toBe("folders.invalid_name");
  });

  // 补：合法结果返回**空串**（没有错误可显示），而不是任何 key。这条防的是
  // 「合法时也渲染一条 alert」——那会让创建/重命名表单在没有错误时看起来像失败了。
  it("合法结果没有错误 key", () => {
    expect(validationErrorMessageKey({ valid: true, sanitized: "开篇" }, "note")).toBe("");
    expect(validationErrorMessageKey({ valid: true, sanitized: "开篇" }, "folder")).toBe("");
  });
});
