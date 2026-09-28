from pathlib import Path
import pytest
from backend.story_state import StoryStateStore
from backend.context_prep import prepare_task_context, check_preview

@pytest.fixture
def sample(tmp_path):
    store = StoryStateStore(tmp_path / 'vault', project_id='audit')
    notes = tmp_path / 'notes'
    notes.mkdir()
    (notes / 'scene.md').write_text('他走进了灯塔。' * 20, encoding='utf-8')
    person = store.create_entity(kind='character', name='巡灯人')
    chapter = store.create_chapter(note_path='scene.md', title='灯塔', status='drafting', pov_entity_id=person['id'])
    fact = store.create_fact(subject_entity_id=person['id'], predicate='真相', object_value='CANON_SECRET_灯标被移走', status='active')
    return store, notes, person, chapter, fact

def prep(sample, **kwargs):
    s, n, p, c, f = sample
    args = dict(task_type='continue', notes_root=str(n), chapter_id=c['id'], purpose='pov_generation', viewer_entity_id=p['id'], fixed_source_ids=[f"fact:{f['id']}"], budget={'max_chars':12000})
    args.update(kwargs)
    return prepare_task_context(s, **args)

def test_misbelief_must_reach_actual_model_input_instead_of_canon(sample):
    s, n, p, c, f = sample
    s.record_cognition(p['id'], record_type='fact', record_id=f['id'], stance='misbelieves', content='BELIEF_灯标从未移动')
    result = prep(sample)
    assert 'BELIEF_灯标从未移动' in result['model_input'], result['model_input']
    assert 'CANON_SECRET_灯标被移走' not in result['model_input']

def test_preview_detects_canon_revision_change(sample):
    s, n, p, c, f = sample
    s.record_cognition(p['id'], record_type='fact', record_id=f['id'], stance='knows')
    result = prep(sample)
    assert f"fact:{f['id']}" in [x['source_id'] for x in result['included']]
    s.update_fact(f['id'], expected_revision_id=f['revision_id'], object_value='UPDATED_新真相')
    assert check_preview(s, result)['action'] == 'rebuild'

def test_missing_pov_must_not_expand_to_unaware_canon(sample):
    s, n, p, c, f = sample
    blank = s.create_chapter(note_path='blank.md', title='无 POV', status='drafting')
    (n / 'blank.md').write_text('雨夜。', encoding='utf-8')
    result = prep(sample, chapter_id=blank['id'], viewer_entity_id=None)
    assert 'CANON_SECRET_灯标被移走' not in result['model_input'], result['model_input']

def test_pov_scope_cannot_disable_its_viewer_filter(sample):
    s, n, p, c, f = sample
    s.record_cognition(p['id'], record_type='fact', record_id=f['id'], stance='misbelieves', content='BELIEF_灯标未移动')
    result = prep(sample, apply_viewer_filter=False)
    assert 'BELIEF_灯标未移动' in result['model_input'], result['model_input']
    assert 'CANON_SECRET_灯标被移走' not in result['model_input']

def test_flashback_supports_independent_reader_position(sample):
    s, n, p, c, f = sample
    past = s.create_position(label='过去', ordinal=10)
    reader = s.create_position(label='披露到第20章', ordinal=20)
    s.record_cognition(p['id'], record_type='fact', record_id=f['id'], stance='knows', from_position_id=past['id'])
    s.record_disclosure(record_type='fact', record_id=f['id'], position_id=reader['id'])
    verdict = s.record_scope(record_type='fact', record_id=f['id'], viewer_entity_id=p['id'], at_position_id=past['id'], reader_position_id=reader['id'])
    assert verdict['allowed']
    result = prep(sample, story_position_id=past['id'], reader_position_id=reader['id'])
    assert f"fact:{f['id']}" in [x['source_id'] for x in result['included']]


def test_same_chapter_body_is_not_duplicated_by_note_channel(sample):
    s, n, p, c, f = sample
    result = prep(sample, fixed_source_ids=[])
    body = (n / 'scene.md').read_text(encoding='utf-8')
    assert result['model_input'].count(body) == 1
