import { describe, expect, it } from 'vitest';
import type { Evidence, SnapshotSource, SpanView } from './api-types';
import { indexCitations } from './citations';

const source: SnapshotSource = {
  source_id: 'a',
  version_id: 'a1',
  text_sha256: 'hash',
  case_id: 'lesson',
  kind: 'document',
  title: 'Письмо',
  text: '😀Ок. Ок.',
  included: true,
  trust: 'primary',
  position: 0,
  locator: 'letter',
};
const evidence: Evidence = { source_id: 'a', fragments: ['Ок'] };
const span: SpanView = {
  source_id: 'a',
  source_version_id: 'a1',
  source_sha256: 'hash',
  fragment: 'Ок',
  start_cp: 1,
  end_cp: 3,
  path: ['facts', 0, 'evidence', 0, 'fragments', 0],
};
const next = { ...span, path: ['timeline', 0, 'evidence', 0, 'fragments', 0] };
function index(
  second: SpanView | undefined,
  extra: SnapshotSource[] = [],
  secondEvidence = evidence,
) {
  return indexCitations(
    { facts: [{ evidence: [evidence] }], timeline: [{ evidence: [secondEvidence] }] },
    [source, ...extra],
    second ? [span, second] : [span],
  );
}

describe('citations in one proposal', () => {
  it('numbers exact repetitions in rendering order while retaining each original path', () => {
    const draft = index(next);
    expect(draft.facts[0]![0]).toMatchObject({ number: 1, repeat: false, span });
    expect(draft.timeline[0]![0]).toMatchObject({ number: 1, repeat: true, span: next });
    expect(draft.timeline[0]![0]!.span).toBe(next);
  });
  it('does not pool identical text at different positions or in another document', () => {
    expect(index({ ...next, start_cp: 5, end_cp: 7 }).timeline[0]![0]).toMatchObject({
      number: 2,
      repeat: false,
    });
    expect(
      index({ ...next, source_id: 'b' }, [{ ...source, source_id: 'b' }], {
        ...evidence,
        source_id: 'b',
      }).timeline[0]![0],
    ).toMatchObject({ number: 2, repeat: false });
  });
  it.each([
    undefined,
    { ...next, source_version_id: 'stale' },
    { ...next, source_sha256: 'other' },
    { ...next, start_cp: 0 },
    { ...next, fragment: 'ок' },
    { ...next, source_id: 'unknown' },
  ])('keeps unresolved or mismatched text visible: %j', (bad) => {
    const rendered = index(bad).timeline[0]![0]!;
    expect(rendered.repeat).toBe(false);
    expect(rendered.span).toBeUndefined();
    expect(rendered.number).toBeUndefined();
  });
  it('never folds a partial overlap and does not invent a quote from another field', () => {
    const partial = { ...next, end_cp: 4, fragment: 'Ок.' };
    expect(index(partial, [], { ...evidence, fragments: ['Ок.'] }).timeline[0]![0]).toMatchObject({
      number: 2,
      repeat: false,
    });
    expect(
      index(next, [], { ...evidence, fragments: ['ок'] }).timeline[0]![0]!.number,
    ).toBeUndefined();
  });
});
