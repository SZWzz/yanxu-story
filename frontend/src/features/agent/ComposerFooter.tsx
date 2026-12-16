import type { StreamProjection } from '../../domain/agentStream';
import { PluginSlotHost } from '../plugins/PluginSlotHost';
import { ComposerMetrics } from './ComposerMetrics';

/** The composer footer: plugin dock readout plus host token/cache metrics. */
export function ComposerFooter({
  projectId,
  sessionId,
  projection,
}: {
  projectId: string;
  sessionId: string | null;
  projection: StreamProjection | undefined;
}) {
  return (
    <>
      <PluginSlotHost slot="composer.dock" projectId={projectId} refreshToken={sessionId ?? 'unbound'} />
      <ComposerMetrics projection={projection} />
    </>
  );
}
