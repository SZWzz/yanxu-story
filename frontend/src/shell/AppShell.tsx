import TokenProbe from "@app/design/probe/TokenProbe";

export default function AppShell() {
  return (
    <div data-react-app="true" className="flex h-screen w-screen items-center justify-center">
      <p>StoryIDE 新版应用已启动</p>
      <TokenProbe />
    </div>
  );
}
