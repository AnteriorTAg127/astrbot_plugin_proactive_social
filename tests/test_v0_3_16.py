"""test_v0_3_16.py —— v0.3.16 测试用例。

覆盖：
- A. _conf_schema.json 仅含 chat_provider_id + embedding_provider_id（无与 Web 面板重复的 filter_*/log_untriggered_enabled）
- B. conversation_state 单条消息不误判 monologue：appropriateness=0.5（neutral），modifier=1.0（不再异常收紧）
- C. conversation_state 多消息同用户占比 ≥ monologue_ratio 仍正确判 monologue：appropriateness=0.0，modifier=1.3
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# 让 tests/ 能 import core/
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_tc_a_schema_no_duplicate_filter_keys():
    """TC-A：_conf_schema.json 仅含 chat_provider_id + embedding_provider_id + summary_provider_id。"""
    schema_path = ROOT / "_conf_schema.json"
    with open(schema_path, encoding="utf-8") as f:
        schema = json.load(f)
    assert set(schema.keys()) == {
        "chat_provider_id",
        "embedding_provider_id",
        "summary_provider_id",
    }
    # 不应含与 Web 面板重复的 filter_* / log_untriggered_enabled
    for k in [
        "filter_enabled",
        "filter_blacklist",
        "filter_meaningless_phrases",
        "filter_short_msg_len",
        "filter_burst_count",
        "filter_burst_window",
        "log_untriggered_enabled",
    ]:
        assert k not in schema


def _make_msg(user_id: str, text: str, ts: float = 0.0, is_wake: bool = False):
    """构造 LogicalMessage 辅助函数。"""
    from core.common.models import LogicalMessage

    return LogicalMessage(
        user_id=user_id,
        nickname=user_id,
        text=text,
        ts=ts,
        group_id="g1",
        is_wake=is_wake,
    )


def test_tc_b_single_message_neutral_modifier():
    """TC-B：单条消息不误判 monologue，appropriateness=0.5，modifier=1.0。

    复现用户反馈日志场景：窗口内仅 1 条用户消息（"纯音乐的山椒。"），
    旧逻辑 max_ratio=1/1=1.0 >= monologue_ratio 误判 monologue →
    appropriateness=0.0 → modifier=1.3 异常收紧阈值。
    v0.3.16 修复后：non_bot < 2 时 appropriateness 基线 0.5，modifier=1.0。
    """
    from core.decision.conversation_state import ConversationStateEvaluator

    cfg = {"conversation_state_monologue_ratio": 0.9}
    recent = [_make_msg("user1", "纯音乐的山椒。", ts=1000.0)]
    state = ConversationStateEvaluator.evaluate(recent, "bot", cfg, 1001.0)
    assert state.is_monologue is False
    assert abs(state.appropriateness - 0.5) < 0.01  # neutral
    assert abs(state.modifier - 1.0) < 0.01  # 不再异常收紧


def test_tc_c_multi_message_same_user_monologue():
    """TC-C：多消息同用户占比 ≥ monologue_ratio 仍正确判 monologue。

    10 条消息中 9 条来自 user1、1 条来自 user2，max_ratio=9/10=0.9 >= 0.9，
    is_monologue=True，appropriateness=0.0，modifier=1.3。
    验证 v0.3.16 的 len(non_bot) >= 2 前置条件没有破坏多消息场景的判定。
    """
    from core.decision.conversation_state import ConversationStateEvaluator

    cfg = {"conversation_state_monologue_ratio": 0.9}
    recent = [
        _make_msg("user1", "消息1", ts=1000.0),
        _make_msg("user1", "消息2", ts=1001.0),
        _make_msg("user1", "消息3", ts=1002.0),
        _make_msg("user1", "消息4", ts=1003.0),
        _make_msg("user1", "消息5", ts=1004.0),
        _make_msg("user1", "消息6", ts=1005.0),
        _make_msg("user1", "消息7", ts=1006.0),
        _make_msg("user1", "消息8", ts=1007.0),
        _make_msg("user1", "消息9", ts=1008.0),
        _make_msg("user2", "其他", ts=1009.0),  # 9/10 = 0.9 >= 0.9
    ]
    state = ConversationStateEvaluator.evaluate(recent, "bot", cfg, 1010.0)
    assert state.is_monologue is True
    assert state.appropriateness == 0.0
    assert abs(state.modifier - 1.3) < 0.01
