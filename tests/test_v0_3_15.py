"""test_v0_3_15.py —— v0.3.15 测试用例。

覆盖：
- A. log_untriggered_enabled=True 时未触发日志正常输出
- B. log_untriggered_enabled=False 时未触发日志不输出
- C. ConfigStore.VALIDATORS 含 log_untriggered_enabled 校验器

测试策略：
- TC-A/TC-B 复用 test_v0_3_13.py 的 _make_scheduler + _seed_message 模式
  （inline 构造 SocialScheduler + mock_log 收集 warning），用高 base_threshold
  强制走未触发分支，分别用 log_untriggered_enabled=True/False 跑 run_batch，
  断言 ``_log`` 是否被以 "warning" 级别调用且消息含 "未触发"。
- TC-C 直接断言 ``ConfigStore.VALIDATORS`` 含新键且类型为 bool。
- 异步测试统一用 ``asyncio.run()`` 包装，不依赖 pytest-asyncio。
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

# 让 tests/ 能 import core/
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _make_scheduler(
    *,
    mock_config,
    mock_llm,
    mock_embed,
    mock_send,
    mock_kv,
    mock_log,
    tmp_data_dir,
):
    """inline 构造 SocialScheduler（复用 conftest.scheduler_factory 行为）。"""
    from core.decision.interest import InterestManager
    from core.scheduler import SocialScheduler
    from core.storage.ratelimit import TokenBucketRateLimiter

    interest_mgr = InterestManager(tmp_data_dir, mock_log)
    rate_limiter = TokenBucketRateLimiter(
        int(mock_config.get("embedding_rate_limit_per_min", 30))
    )
    sched = SocialScheduler(
        config_getter=lambda: mock_config,
        interest_mgr=interest_mgr,
        send_fn=mock_send,
        llm_fn=mock_llm,
        embed_fn=mock_embed,
        rate_limiter=rate_limiter,
        kv_get_fn=mock_kv.get,
        kv_set_fn=mock_kv.set,
        log_fn=mock_log,
        data_dir=tmp_data_dir,
    )
    sched._group_enable_cache = {}
    return sched


async def _seed_message(
    sched,
    group_id,
    text,
    ts=None,
    user_id="u1",
    nickname="Alice",
    umo="aiocqhttp:g1",
    is_wake=False,
):
    """调用 on_message 喂入消息，然后取消自动调度的批次任务。"""
    if ts is None:
        ts = time.time()
    await sched.on_message(
        group_id=group_id,
        umo=umo,
        user_id=user_id,
        nickname=nickname,
        text=text,
        ts=ts,
        is_wake=is_wake,
    )
    g = sched._get_group(group_id)
    t = g.get("batch_task")
    if t is not None and not t.done():
        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass
        g["batch_task"] = None


def _set_interest(
    sched, make_interest_data, centroids=None, high_kw=None, hate_kw=None
):
    """直接设置 interest_mgr._data，避免走 LLM/embed 流程。"""
    sched._interest_mgr._data = make_interest_data(
        centroids=centroids or {},
        high_kw=high_kw or [],
        hate_kw=hate_kw or [],
    )


def _run_untriggered_case(
    *,
    mock_config,
    mock_llm,
    mock_embed,
    mock_send,
    mock_kv,
    mock_log,
    tmp_data_dir,
    make_interest_data,
    log_untriggered_enabled: bool,
) -> list[tuple[str, str]]:
    """跑一次 run_batch 未触发路径，返回 mock_log.calls 快照。

    构造：高 base_threshold（2.0）+ 不命中关键词的普通消息 → final_score 必然
    < threshold → 走 batch_pipeline.py 未触发 warning 分支。
    """
    mock_config["log_untriggered_enabled"] = log_untriggered_enabled

    async def _run():
        sched = _make_scheduler(
            mock_config=mock_config,
            mock_llm=mock_llm,
            mock_embed=mock_embed,
            mock_send=mock_send,
            mock_kv=mock_kv,
            mock_log=mock_log,
            tmp_data_dir=tmp_data_dir,
        )
        mock_config["group_mode"] = "all"
        mock_config["glance_enable"] = False
        mock_config["enable_vector_channel"] = False
        mock_config["base_threshold"] = 2.0  # 高阈值 → 必不触发
        _set_interest(sched, make_interest_data, centroids={})
        mock_embed.set("无关消息", [1.0, 0, 0, 0, 0, 0, 0, 0])
        await _seed_message(sched, "g1", "无关消息")
        mock_log.reset()
        await sched.run_batch("g1")
        return list(mock_log.calls)

    return asyncio.run(_run())


def test_tc_a_log_untriggered_enabled_true_logs(
    mock_config,
    mock_llm,
    mock_embed,
    mock_send,
    mock_kv,
    mock_log,
    tmp_data_dir,
    make_interest_data,
):
    """TC-A：log_untriggered_enabled=True（默认）时未触发日志正常输出。

    断言：mock_log 收到至少一条 warning 级别且消息含 "未触发"。
    """
    calls = _run_untriggered_case(
        mock_config=mock_config,
        mock_llm=mock_llm,
        mock_embed=mock_embed,
        mock_send=mock_send,
        mock_kv=mock_kv,
        mock_log=mock_log,
        tmp_data_dir=tmp_data_dir,
        make_interest_data=make_interest_data,
        log_untriggered_enabled=True,
    )
    warnings = [msg for lv, msg in calls if lv == "warning"]
    untriggered = [w for w in warnings if "未触发" in w and "group=g1" in w]
    assert len(untriggered) >= 1, (
        f"log_untriggered_enabled=True 时应输出未触发 warning 日志，"
        f"warnings={warnings}; all_calls={calls}"
    )


def test_tc_b_log_untriggered_enabled_false_no_log(
    mock_config,
    mock_llm,
    mock_embed,
    mock_send,
    mock_kv,
    mock_log,
    tmp_data_dir,
    make_interest_data,
):
    """TC-B：log_untriggered_enabled=False 时未触发日志不输出。

    断言：mock_log 未收到任何含 "未触发" 的 warning 消息。
    """
    calls = _run_untriggered_case(
        mock_config=mock_config,
        mock_llm=mock_llm,
        mock_embed=mock_embed,
        mock_send=mock_send,
        mock_kv=mock_kv,
        mock_log=mock_log,
        tmp_data_dir=tmp_data_dir,
        make_interest_data=make_interest_data,
        log_untriggered_enabled=False,
    )
    warnings = [msg for lv, msg in calls if lv == "warning"]
    untriggered = [w for w in warnings if "未触发" in w and "group=g1" in w]
    assert len(untriggered) == 0, (
        f"log_untriggered_enabled=False 时不应输出未触发 warning 日志，"
        f"但找到 {untriggered}; warnings={warnings}; all_calls={calls}"
    )


def test_tc_c_config_store_has_validator():
    """TC-C：ConfigStore.VALIDATORS 含 log_untriggered_enabled 校验器。

    v0.3.17 默认值变更：DEFAULT_CONFIG["log_untriggered_enabled"] 由 True 改为 False
    （用户反馈不想要判断失败日志，需要时可开启）。原断言 is True 同步改为 is False。
    """
    from core.storage.config_store import ConfigStore

    assert "log_untriggered_enabled" in ConfigStore.VALIDATORS, (
        "ConfigStore.VALIDATORS 应包含 log_untriggered_enabled 键"
    )
    typ, lo, hi = ConfigStore.VALIDATORS["log_untriggered_enabled"]
    assert typ is bool, f"log_untriggered_enabled 类型应为 bool，实际为 {typ}"
    assert lo is None, f"log_untriggered_enabled 下限应为 None，实际为 {lo}"
    assert hi is None, f"log_untriggered_enabled 上限应为 None，实际为 {hi}"
    # v0.3.17：DEFAULT_CONFIG 默认值由 True 改为 False
    assert ConfigStore.DEFAULT_CONFIG.get("log_untriggered_enabled") is False, (
        "ConfigStore.DEFAULT_CONFIG.log_untriggered_enabled 默认值应为 False（v0.3.17 变更）"
    )
