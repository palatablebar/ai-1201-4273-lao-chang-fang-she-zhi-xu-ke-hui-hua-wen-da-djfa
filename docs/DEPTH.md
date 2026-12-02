# 规则和回归索引

## 功能模块

| 模块 | 使用者动作 | 入口 | 核心文件 | 回归测试 |
|---|---|---|---|---|
| M1 shoot_terms | 组合词条按业务域和有效期解析，再沿别名展开。 | `shoot_terms.service` | `src/locationclause/shoot_terms/rewrite.py` `src/locationclause/shoot_terms/contracts.py` | `tests/test_shoot_terms.py` |
| M2 permit_passages | 维护倒排索引，并把业务域的独立召回与词语召回做秩融合。 | `permit_passages.service` | `src/locationclause/permit_passages/retrieval.py` `src/locationclause/permit_passages/contracts.py` | `tests/test_permit_passages.py` |
| M3 location_context | 用场地工种标签消歧续问中的空间指代 | `location_context.service` | `src/locationclause/location_context/decisions.py` `src/locationclause/location_context/contracts.py` | `tests/test_location_context.py` |
| M4 permit_entitlement | 按经办人及允许的场地范围再次核对访问 | `permit_entitlement.service` | `src/locationclause/permit_entitlement/decisions.py` `src/locationclause/permit_entitlement/contracts.py` | `tests/test_permit_entitlement.py` |
| M5 revision_embargo | 有同系新版时旧条款不进入引用 | `revision_embargo.service` | `src/locationclause/revision_embargo/decisions.py` `src/locationclause/revision_embargo/contracts.py` | `tests/test_revision_embargo.py` |
| M6 citation_spans | 从持证版本提取可逐字核对的字符片段 | `citation_spans.service` | `src/locationclause/citation_spans/decisions.py` `src/locationclause/citation_spans/contracts.py` | `tests/test_citation_spans.py` |
| M7 permit_answer | 按交付门槛生成业务动作，附参考数据和诊断。 | `permit_answer.service` | `src/locationclause/permit_answer/publication.py` `src/locationclause/permit_answer/contracts.py` | `tests/test_permit_answer.py` |

## 边界回归

| 编号 | 业务边界 | 处理位置 | 测试 |
|---|---|---|---|
| TRAP-54 | 更新词条后下一次检索使用新展开。 | `src/locationclause/shoot_terms/rewrite.py` | `tests/test_shoot_terms.py::TestBusinessRules::test_replacement_drops_previous_expansion` |
| TRAP-50 | 两个召回通道用名次合并，重复候选未重复占位。 | `src/locationclause/permit_passages/retrieval.py` | `tests/test_permit_passages.py::TestBusinessRules::test_reciprocal_ranking` |
| TRAP-42 | 未来版本及撤回记录被排除。 | `src/locationclause/permit_passages/retrieval.py` | `tests/test_permit_passages.py::TestBusinessRules::test_visibility_clock` |
| TRAP-43 | 没有可交付候选时给出空动作和原因。 | `src/locationclause/permit_answer/publication.py` | `tests/test_permit_answer.py::TestBusinessRules::test_empty_decision` |
| TRAP-53 | 同条业务记录重放时其他写请求不会改写结果；重排在预期版本中确定。 | `src/locationclause/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_request_does_not_inherit_previous_candidates` |
| TRAP-26 | 两个调用方不能用同一旧版本各自推进发布。 | `src/locationclause/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_stale_revision_does_not_publish` |
| TRAP-14 | 同一批内重复业务键被一并隔离。 | `src/locationclause/shoot_terms/service.py` | `tests/test_shoot_terms.py::TestBusinessRules::test_reject_duplicate_references` |
| TRAP-45 | 引用的开区间位置准确保留了多字节与组合字符。 | `src/locationclause/citation_spans/decisions.py` | `tests/test_citation_spans.py::TestBusinessRules::test_source_character_offsets` |
| TRAP-55 | 俗称经多跳别名展开后仍能从倒排索引命中条款，并逐字引用原文。 | `src/locationclause/shoot_terms/rewrite.py` `src/locationclause/journal.py` | `tests/test_alias_retrieval_flow.py::TestColloquialNightShootFlow::test_multi_hop_alias_reaches_clause_with_verifiable_original_text` |
| TRAP-56 | 只剩一个引文名额时，仅命中别名的补充说明不挤掉原词限制句。 | `src/locationclause/citation_spans/decisions.py` | `tests/test_citation_spans.py::TestBusinessRules::test_single_slot_keeps_root_sentence_over_alias_supplement` |
| TRAP-57 | 图标与全角中文标点下，引用字符位置能切回原文。 | `src/locationclause/citation_spans/decisions.py` | `tests/test_citation_spans.py::TestBusinessRules::test_offsets_round_trip_with_icon_and_chinese_punctuation` |
| TRAP-58 | 新增有效别名后，原已达标的直中条款不因得分稀释被拒。 | `src/locationclause/permit_passages/retrieval.py` | `tests/test_permit_passages.py::TestAliasScoring::test_new_alias_cannot_dilute_a_direct_hit_score` |
| TRAP-59 | 别名成环停止扩展；预算超额时原词的倒排命中仍然保留。 | `src/locationclause/shoot_terms/rewrite.py` | `tests/test_shoot_terms.py::TestBusinessRules::test_ring_with_extra_nodes_stops_expansion_without_looping` `tests/test_alias_retrieval_flow.py::TestColloquialNightShootFlow::test_budget_overflow_keeps_root_posting_hits` |
