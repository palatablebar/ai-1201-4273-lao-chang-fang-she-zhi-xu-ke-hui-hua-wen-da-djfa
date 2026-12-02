import json
from pathlib import Path
from unittest import TestCase

from locationclause.schema import PermitQuestion, PermittedPassage, PermitReview, terms
from locationclause.shoot_terms import service
from locationclause.shoot_terms import rewrite as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'warehouse_location_permits.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['shoot_terms']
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


    def test_scoped_dictionary_beats_global(self):
        preferred = ROWS[0]
        lower = dict(preferred, ref='common-rule', scope='global', expansions=['irrelevant'])
        draft = incoming()
        service.evaluate(draft, [lower, *ROWS])
        self.assertIn(preferred['ref'], draft.permit_trace['glossary_rules'])
        self.assertNotIn('irrelevant', draft.scene_terms)

    def test_replacement_drops_previous_expansion(self):
        # TRAP-54: a replaced glossary must not leak its old terms into the next index scan.
        first = incoming()
        service.evaluate(first, ROWS)
        patch = dict(ROWS[0], expansions=['fresh-profile-term'])
        after, rejected = service.apply_patch(ROWS, [patch], 2)
        current = incoming()
        service.evaluate(current, after)
        self.assertEqual(rejected, [])
        self.assertIn('fresh', current.scene_terms)
        self.assertNotIn('fresh', first.scene_terms)

    def test_alias_cycle_does_not_duplicate_tokens(self):
        one = ROWS[0]
        two = dict(one, ref='ring-closing', form=one['expansions'][0], expansions=[one['form']])
        result = incoming()
        service.evaluate(result, [one, two])
        self.assertEqual(result.restricted_hits['alias_cycle_stopped'], 1)
        self.assertEqual(len(result.scene_terms), len(set(result.scene_terms)))

    def test_multi_hop_aliases_expand_through_the_glossary(self):
        # A colloquial form must reach canonical terms two hops away so the inverted
        # index can answer the night-shoot question from alias-only postings.
        chain = [
            {'ref': 'hop-0', 'form': '夜拍', 'expansions': ['夜班拍摄'], 'scope': 'desk', 'priority': 4, 'starts': 19700},
            {'ref': 'hop-1', 'form': '夜班拍摄', 'expansions': ['夜间拍摄'], 'scope': 'desk', 'priority': 3, 'starts': 19700},
            {'ref': 'hop-2', 'form': '夜间拍摄', 'expansions': ['场地许可'], 'scope': 'desk', 'priority': 2, 'starts': 19700},
        ]
        result = incoming()
        service.evaluate(result, chain)
        self.assertIn('夜拍', result.root_terms)
        for expected in ('夜班拍摄', '夜间拍摄', '场地许可'):
            self.assertIn(expected, result.scene_terms)
        self.assertEqual(result.restricted_hits.get('alias_cycle_stopped', 0), 0)

    def test_ring_with_extra_nodes_stops_expansion_without_looping(self):
        chain = [
            {'ref': 'ring-0', 'form': '夜拍', 'expansions': ['夜班拍摄'], 'scope': 'desk', 'priority': 4, 'starts': 19700},
            {'ref': 'ring-1', 'form': '夜班拍摄', 'expansions': ['夜间拍摄'], 'scope': 'desk', 'priority': 3, 'starts': 19700},
            {'ref': 'ring-2', 'form': '夜间拍摄', 'expansions': ['夜拍'], 'scope': 'desk', 'priority': 2, 'starts': 19700},
        ]
        result = incoming()
        service.evaluate(result, chain)
        self.assertGreaterEqual(result.restricted_hits['alias_cycle_stopped'], 1)
        self.assertEqual(len(result.scene_terms), len(set(result.scene_terms)))

    def test_expansion_budget_overflow_keeps_original_root_terms(self):
        # Even when the alias fan-out exceeds the expansion budget, the operator's own
        # wording must survive so its inverted-index postings still produce direct hits.
        wide = [{'ref': 'root-rule', 'form': '夜拍', 'expansions': ['夜班拍摄'],
                 'scope': 'desk', 'priority': 4, 'starts': 19700}]
        wide += [{'ref': f'wide-{index:02d}', 'form': f'夜班拍摄',
                  'expansions': [f'扩展词{index:02d}'], 'scope': 'desk',
                  'priority': 1, 'starts': 19700} for index in range(25)]
        result = incoming()
        service.evaluate(result, wide)
        self.assertIn('夜拍', result.scene_terms)
        self.assertEqual(result.root_terms, tuple(dict.fromkeys(terms(result.permit_trace['rewritten']))))
        self.assertLessEqual(len(result.scene_terms), 40)
