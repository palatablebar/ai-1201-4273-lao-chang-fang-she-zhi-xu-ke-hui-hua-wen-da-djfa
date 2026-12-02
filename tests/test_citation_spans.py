import json
from pathlib import Path
from unittest import TestCase

from locationclause.schema import PermitQuestion, PermittedPassage, PermitReview
from locationclause.citation_spans import service
from locationclause.citation_spans import decisions as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'warehouse_location_permits.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['citation_spans']
BASE_FACTS = ('location_id', 'shoot_context', 'permit_at')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **shoot_facts):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | shoot_facts}
    return PermitReview(PermitQuestion.parse(request))



def ready(values, **request):
    frame = incoming(**request)
    frame.visible_passages['option'] = PermittedPassage('option','candidate','north',values)
    return frame


class TestBusinessRules(TestCase):
    def test_reject_duplicate_references(self):
        # TRAP-14: same sheet has two competing updates for a single business key.
        updates = [ROWS[0], ROWS[0]]
        stored, denied = service.apply_patch([], updates, 1)
        self.assertEqual(stored, [])
        self.assertEqual([row['code'] for row in denied], ['duplicate_patch_key'] * 2)

    def test_all_supplied_rows_round_trip(self):
        stored, denied = service.apply_patch([], ROWS, 1)
        self.assertEqual(denied, [])
        self.assertEqual(len(stored), len(ROWS))
        actual = [type(row['ref']) for row in stored]
        self.assertEqual(actual, [str] * len(ROWS))

    def test_tombstone_writes_one_record(self):
        stored, _ = service.apply_patch([], ROWS, 1)
        after, denied = service.apply_patch(stored, [{'ref': ROWS[0]['ref'], 'delete': True}], 2)
        self.assertEqual(denied, [])
        self.assertEqual(len(after), len(stored) - 1)
        self.assertNotIn(ROWS[0]['ref'], {row['ref'] for row in after})


    def test_source_character_offsets(self):
        # TRAP-45: character offsets use original text, including full width and astral characters.
        original = '  📋 ＫＯＺＯ 重量。第二条与旧政策无关。'
        permit_citations = engine.quotes(original, {'kozo'}, ROWS[0])[0]
        hits, start, end, excerpt = permit_citations
        self.assertEqual(hits, 1)
        self.assertEqual((start, excerpt), (2, '📋 ＫＯＺＯ 重量。'))
        self.assertEqual(original[start:end], excerpt)

    def test_missing_relevant_content_removes_passage(self):
        absent = ready({'clause_version':'issue-41','field':'nothing close'})
        service.evaluate(absent, ROWS)
        self.assertEqual(absent.restricted_hits['permit_no_evidence'], 1)

    def test_output_span_is_tied_to_version(self):
        snippet = '。'.join([DATA['demand']['query'], 'current end'])
        found = ready({'clause_version':'issue-51','field':snippet})
        service.evaluate(found, ROWS)
        citation = found.visible_passages['option'].shoot_facts['citations'][0]
        self.assertEqual((citation['version'],citation['excerpt']), ('issue-51', DATA['demand']['query'] + '。'))

    def test_single_slot_keeps_root_sentence_over_alias_supplement(self):
        # With only one citation slot, a fragment carrying the operator's own word beats a
        # supplement whose overlap is entirely on alias-expanded terms.
        policy = dict(ROWS[0], sentences=1)
        original = '场地许可 的夜间拍摄补充说明仅适用于南库。夜拍 照明须在封场前断电。'
        cues = {'夜拍', '照明', '场地许可', '夜间拍摄'}
        fragments = engine.quotes(original, cues, policy, root_terms={'夜拍', '照明'})
        self.assertEqual(len(fragments), 1)
        _, start, end, excerpt = fragments[0]
        self.assertEqual(excerpt, '夜拍 照明须在封场前断电。')
        self.assertEqual(original[start:end], excerpt)

    def test_root_tie_falls_back_to_total_coverage(self):
        policy = dict(ROWS[0], sentences=1)
        original = '夜拍 限制一条。夜拍 照明 布光 限制二条。'
        cues = {'夜拍', '照明', '布光'}
        fragments = engine.quotes(original, cues, policy, root_terms={'夜拍'})
        _, _, _, excerpt = fragments[0]
        self.assertEqual(excerpt, '夜拍 照明 布光 限制二条。')

    def test_offsets_round_trip_with_icon_and_chinese_punctuation(self):
        # Icons and full-width Chinese punctuation must not shift character offsets: the
        # stored span slices back to the exact excerpt from the licensed source text.
        original = '📋 夜拍 条款：照明 须用低温灯具；封场后统一断电。第二条与旧政策无关。'
        fragments = engine.quotes(original, {'夜拍', '照明'}, ROWS[0], root_terms={'夜拍'})
        self.assertTrue(fragments)
        for _, start, end, excerpt in fragments:
            self.assertEqual(original[start:end], excerpt)
        self.assertTrue(fragments[0][3].startswith('📋'))
        # The Chinese semicolon is a configured sentence boundary; the span stops exactly
        # there and the next segment is excluded from the citation.
        self.assertEqual(fragments[0][3], '📋 夜拍 条款：照明 须用低温灯具；')
        self.assertLess(fragments[0][2], original.index('第二条'))
