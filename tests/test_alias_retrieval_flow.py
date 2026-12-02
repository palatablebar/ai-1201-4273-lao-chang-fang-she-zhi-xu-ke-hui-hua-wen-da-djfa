import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from locationclause.desk import PermitDesk


def glossary_chain():
    # Colloquial form -> two-hop alias -> canonical term used in the clause keywords.
    return [
        {'ref': 'colloquial', 'form': '夜拍', 'expansions': ['夜班拍摄'],
         'scope': 'desk', 'priority': 4, 'starts': 0},
        {'ref': 'mid-hop', 'form': '夜班拍摄', 'expansions': ['夜间拍摄'],
         'scope': 'desk', 'priority': 3, 'starts': 0},
    ]


def passages():
    return [
        {
            'ref': 'night-clause',
            'label': '二号厂房夜拍条款',
            'group': 'north',
            'field': '📋 夜间拍摄 须使用低温灯具；封场后统一断电。',
            'keywords': ['夜间拍摄'],
            'location_code': 'east-yard',
            'starts': 0,
            'ends': None,
            'quality': 0.9,
            'topics': ['night'],
            'access_class': 'permit-site',
            'clause_family': 'first-family',
            'issued_at': 100,
            'clause_version': 'edition-101',
        },
    ]


def policies():
    return {
        'location_context': [
            {'ref': 'desk-policy', 'starts': 0, 'weight': 0.55, 'tags': ['night'],
             'minimum': 0, 'boost': 0.7},
        ],
        'permit_entitlement': [
            {'ref': 'desk-policy', 'starts': 0, 'weight': 0.55, 'target': 'permit-site',
             'actors': ['operator'], 'allowed': True},
        ],
        'revision_embargo': [
            {'ref': 'desk-policy', 'starts': 0, 'weight': 0.55, 'field': 'issued_at',
             'ceiling': 100000, 'tenure': 1},
        ],
        'citation_spans': [
            {'ref': 'desk-policy', 'starts': 0, 'weight': 1.0, 'sentences': 1,
             'minimum': 1, 'limit': 132},
        ],
        'permit_answer': [
            {'ref': 'desk-delivery', 'group_cap': 5, 'min_score': 0, 'starts': 0},
        ],
    }


def release(rows):
    operations = {'shoot_terms': glossary_chain(), 'permit_passages': rows}
    operations.update(policies())
    return {'command': f'load-{len(rows)}', 'expected': 0, 'reason': '端到端夹具',
            'operations': operations}


def question(query='二号厂房 夜拍 怎么办'):
    return {'query': query, 'at': 20000, 'actor': 'operator', 'scope': 'desk',
            'limit': 5, 'facts': {'location_id': 'east-yard', 'permit_at': 20000}}


class TestColloquialNightShootFlow(TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.desk = PermitDesk(Path(self.directory.name) / 'flow.sqlite')

    def publish_and_ask(self, rows, query='二号厂房 夜拍 怎么办'):
        self.desk.publish(release(rows))
        return self.desk.lookup(question(query))

    def test_multi_hop_alias_reaches_clause_with_verifiable_original_text(self):
        answer = self.publish_and_ask(passages())
        self.assertEqual(answer['context']['decision'], 'ask-permit_ready')
        self.assertEqual([item['ref'] for item in answer['result']], ['night-clause'])
        citation = answer['result'][0]['citations'][0]
        source = passages()[0]['field']
        # The character span must slice back to the exact licensed source text,
        # including the leading icon and the Chinese semicolon boundary.
        self.assertEqual(source[citation['start']:citation['end']], citation['excerpt'])
        self.assertEqual(citation['excerpt'], '📋 夜间拍摄 须使用低温灯具；')
        self.assertEqual(citation['version'], 'edition-101')

    def test_postings_resolve_alias_token_to_the_clause(self):
        self.desk.publish(release(passages()))
        with self.desk.journal.transaction() as db:
            profile = self.desk.journal.head(db)
            alias_hits = self.desk.journal.find_refs(db, 'permit_passages', profile, ('夜间拍摄',))
            root_hits = self.desk.journal.find_refs(db, 'permit_passages', profile, ('夜拍',))
        self.assertEqual(alias_hits, {'night-clause'})
        # 夜拍 only appears in the query, not in the indexed clause text, so the alias
        # lane is what surfaces the clause; the root term itself is kept on the frame.
        self.assertEqual(root_hits, set())

    def test_budget_overflow_keeps_root_posting_hits(self):
        rows = passages()
        rows.append({
            'ref': 'root-word-clause',
            'label': '夜拍值守条款',
            'group': 'south',
            'field': '夜拍 值守人员从东门登记。',
            'keywords': ['夜拍'],
            'location_code': 'east-yard',
            'starts': 0,
            'ends': None,
            'quality': 0.8,
            'topics': ['night'],
            'access_class': 'permit-site',
            'clause_family': 'second-family',
            'issued_at': 100,
            'clause_version': 'edition-202',
        })
        # A wide fan-out that exceeds the rewrite expansion budget (18).
        wide = [dict(rule) for rule in glossary_chain()]
        wide += [{'ref': f'fan-{index:02d}', 'form': '夜间拍摄',
                  'expansions': [f'扩展词{index:02d}'], 'scope': 'desk',
                  'priority': 1, 'starts': 0} for index in range(25)]
        command = release(rows)
        command['operations']['shoot_terms'] = wide
        command['command'] = 'load-wide'
        self.desk.publish(command)
        answer = self.desk.lookup(question())
        refs = {item['ref'] for item in answer['result']}
        # Even with overflow, the root word's own inverted-index hit is retained.
        self.assertIn('root-word-clause', refs)
        # The multi-hop alias lane still resolves the clause the colloquial word names.
        self.assertIn('night-clause', refs)

    def test_alias_cycle_stops_and_answer_still_delivers(self):
        cyclic = glossary_chain() + [
            {'ref': 'ring-close', 'form': '夜间拍摄', 'expansions': ['夜拍'],
             'scope': 'desk', 'priority': 2, 'starts': 0},
        ]
        command = release(passages())
        command['operations']['shoot_terms'] = cyclic
        command['command'] = 'load-cycle'
        self.desk.publish(command)
        answer = self.desk.lookup(question())
        self.assertEqual(answer['context']['decision'], 'ask-permit_ready')
        self.assertGreaterEqual(answer['reasons'].get('alias_cycle_stopped', 0), 1)
        self.assertEqual([item['ref'] for item in answer['result']], ['night-clause'])
