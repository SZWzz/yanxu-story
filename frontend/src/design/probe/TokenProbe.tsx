// 用于验证 beautiful-ui 基础层已生效：这些类名全部来自 globals.css 的 @theme inline 块，
// 若基础层被裁剪，它们不会产生任何样式。
export default function TokenProbe() {
  return (
    <div data-token-probe="true" className="rounded-window bg-ink text-ink-3 shadow-overlay">
      probe
    </div>
  );
}
