import { mkdirSync } from 'node:fs';
import { join } from 'node:path';

/**
 * Where a spec may write a screenshot or a measurement report.
 *
 * The gate used to write straight into `docs/implementation/**`, which is committed
 * evidence: every run rewrote 9 tracked PNGs, so a screenshot in the repository no
 * longer matched the document that describes it and nobody could tell which copy was
 * real (2026-12-02 scorecard, item 4).
 *
 * Default: `frontend/test-results/evidence/`, which is already git-ignored and is
 * attached to the report. Opt in to the committed location only when you are
 * deliberately refreshing the evidence:
 *
 *     STORYIDE_EVIDENCE_DIR=docs/implementation/evidence/hup/visual \
 *       npm --prefix frontend run test:browser -- plan-authoring
 *
 * The directory is created on demand, so callers keep using a plain constant.
 */
export function evidenceDir(...segments: string[]): string {
  const override = (process.env.STORYIDE_EVIDENCE_DIR ?? '').trim();
  const base = override
    ? join(process.cwd(), '..', override)
    : join(process.cwd(), 'test-results', 'evidence');
  const directory = join(base, ...segments);
  mkdirSync(directory, { recursive: true });
  return directory;
}
