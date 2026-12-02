import json
from pathlib import Path
from unittest import TestCase

from locationclause.schema import PermitQuestion, PermittedPassage, PermitReview
from locationclause.permit_passages import service
from locationclause.permit_passages import retrieval as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'warehouse_location_permits.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['permit_passages']
BASE_FACTS = ('location_id', 'shoot_context', 'permit_at')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **shoot_facts):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | shoot_facts}
    return PermitReview(PermitQuestion.parse(request))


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


    def test_visibility_clock(self):
        # TRAP-42: a future record cannot influence the current decision.
        frame = incoming()
        frame.scene_terms = tuple(ROWS[0]['keywords'])
        frame.internal['grants'] = {entry.get('access_class') for entry in ROWS}
        frame.permit_trace['rewritten'] = frame.demand.query
        service.evaluate(frame, ROWS)
        self.assertIn(ROWS[0]['ref'], frame.visible_passages)
        self.assertNotIn(ROWS[-1]['ref'], frame.visible_passages)
        frame.withdrawn.add(ROWS[0]['ref'])
        frame.visible_passages.clear()
        service.evaluate(frame, ROWS)
        self.assertNotIn(ROWS[0]['ref'], frame.visible_passages)

    def test_reciprocal_ranking(self):
        # TRAP-50: a higher raw-score scale does not alter rank fusion; ignore repeated keys.
        merged = engine.reciprocal(((2, ('b','a','a')), (1, ('a','b','c'))))
        bias = engine.RRF_OFFSET if hasattr(engine, 'RRF_OFFSET') else engine.rank_offset()
        self.assertAlmostEqual(merged['b'], 2 / (bias + 1) + 1 / (bias + 2))
        self.assertAlmostEqual(merged['a'], 2 / (bias + 2) + 1 / (bias + 1))
        self.assertLess(merged['c'], merged['a'])

    def test_index_emits_only_distinct_token_keys(self):
        pairs = list(service.index_rows(ROWS))
        self.assertEqual(len(set(pairs)), len(pairs))
        self.assertGreater(len(pairs), len(ROWS))


def passage_row(ref, label, field, keywords, quality=0.8):
    return {'ref': ref, 'label': label, 'group': 'north', 'field': field,
            'keywords': keywords, 'starts': 19700, 'ends': None, 'quality': quality,
            'access_class': 'permit-site', 'clause_version': 'edition-x',
            'location_code': 'east-yard', 'issued_at': 19700}


class TestAliasScoring(TestCase):
    def setUp(self):
        self.frame = incoming()
        self.frame.internal['grants'] = {'permit-site'}
        self.frame.indexed = None

    def score_of(self, rows, root_terms, alias_terms):
        frame = incoming()
        frame.internal['grants'] = {'permit-site'}
        frame.indexed = None
        frame.root_terms = tuple(root_terms)
        frame.scene_terms = tuple(dict.fromkeys((*root_terms, *alias_terms)))
        service.evaluate(frame, rows)
        return frame

    def test_new_alias_cannot_dilute_a_direct_hit_score(self):
        # A direct hit that passes the evidence floor before a new alias is published must
        # keep at least the same lexical score once alias-only terms join the query.
        rows = [passage_row('direct', '夜拍限制条款', '夜拍 作业必须在封场前结束。', ['夜间拍摄'])]
        before = self.score_of(rows, ('夜拍',), ())
        after = self.score_of(rows, ('夜拍',), ('夜间拍摄', '场地许可', '布光'))
        baseline = before.visible_passages['direct'].score
        widened = after.visible_passages['direct'].score
        self.assertGreaterEqual(widened, baseline)

    def test_alias_only_bonus_never_turns_negative(self):
        rows = [passage_row('alias-only', '南库布光补充说明',
                            '场地许可 的补充说明适用于南库。', ['夜间拍摄'])]
        frame = self.score_of(rows, ('夜拍',), ('夜间拍摄',))
        self.assertIn('alias-only', frame.visible_passages)
        self.assertGreater(frame.visible_passages['alias-only'].score, 0)

    def test_root_hit_outranks_alias_only_match(self):
        # Extra alias terms must not distort ordering: the clause carrying the operator's
        # own word stays ahead of the alias-keyword-only supplement.
        rows = [
            passage_row('root-clause', '夜拍限制条款', '夜拍 作业必须在封场前结束。', ['夜间拍摄']),
            passage_row('alias-clause', '南库布光补充说明', '场地许可 的补充说明适用于南库。', ['夜间拍摄']),
        ]
        frame = self.score_of(rows, ('夜拍',), ('夜间拍摄', '场地许可'))
        ordered = [entry.ref for entry in frame.ordered()]
        self.assertEqual(ordered[0], 'root-clause')

    def test_token_in_both_sets_is_scored_as_root(self):
        rows = [passage_row('mixed', '夜拍条款', '夜拍 夜间拍摄 须在封场前结束。', ['夜间拍摄'])]
        frame = self.score_of(rows, ('夜拍', '夜间拍摄'), ())
        self.assertIn('mixed', frame.visible_passages)
        self.assertEqual(set(frame.visible_passages['mixed'].shoot_facts['matched']), {'夜间拍摄', '夜拍'})
