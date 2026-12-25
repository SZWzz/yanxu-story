import { SharedProviderPool } from '../providers/SharedProviderPool';
import type { ProviderPoolItem } from '../../services/simulations';

/**
 * Thin wrapper around the unified SharedProviderPool used by `智能体 › 模型供应商凭据池`.
 */
export function ProviderPoolManager({
  projectId,
  providers,
  onProvidersUpdated,
  onNotice,
}: {
  projectId: string;
  providers: ProviderPoolItem[];
  onProvidersUpdated?: (items: ProviderPoolItem[]) => void;
  onNotice?: (text: string) => void;
}) {
  return (
    <SharedProviderPool
      projectId={projectId}
      providers={providers}
      onProvidersUpdated={onProvidersUpdated}
      onNotice={onNotice}
      allowSetGlobalDefault={false}
    />
  );
}
