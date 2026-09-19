import TokenProbe from "@app/design/probe/TokenProbe";

export default function AppShell() {
  return (
    <div data-react-app="true" className="flex h-screen w-screen items-center justify-center">
      <p>StoryIDE 新版应用已启动</p>
      {/* 中英混排样本：刻意不带内联 font-family，验证的是从 :root 继承的 --font-sans。 */}
      <p data-cjk-sample="true">
        汉字渲染检验：他抬起头，看见天边最后一抹余晖正在退去——「要不要走？」她问。
      </p>
      <TokenProbe />
    </div>
  );
}
