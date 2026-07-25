"""test_v0_3_15.py —— v0.3.15 测试用例（v0.3.17 重写）。

v0.3.15 原测试覆盖 log_untriggered_enabled 开关行为。v0.3.17 起未触发 warning
日志已完全移除（用户反馈不需要判断失败日志），本测试改为验证移除效果：

- A. 未触发场景不输出任何含 "未触发" 的 warning 日志（移除验证）
- B. ConfigStore 不再包含 log_untriggered_enabled 配置项（移除验证）

测试策略：
- TC-A 复用 test_v0_3_13.py 的 _make_scheduler + _seed_message 模式
  （inline 构造 SocialScheduler + mock_log 收集 warning），用高 base_threshold
  强制走未触发分支，断言 mock_log 未收到任何含 "未触发" 的 warning。
- TC-B 直接断言 ConfigStore.DEFAULT_CONFIG 和 VALIDATORS 均不含
  log_untriggered_enabled 键。
- 异步测试统一用 asyncio.run() 包装，不依赖 pytest-asyncio。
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


def test_tc_a_untriggered_log_removed(
    mock_config,
    mock_llm,
    mock_embed,
    mock_send,
    mock_kv,
    mock_log,
    tmp_data_dir,
    make_interest_data,
):
    """TC-A：未触发场景不输出任何含 "未触发" 的 warning 日志。

    v0.3.17 变更：未触发 warning 日志已完全移除（用户反馈不需要判断失败日志）。
    决策数据仍写入 decision_log，可在 Dashboard 查看。
    """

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

    calls = asyncio.run(_run())
    warnings = [msg for lv, msg in calls if lv == "warning"]
    untriggered = [w for w in warnings if "未触发" in w and "group=g1" in w]
    assert len(untriggered) == 0, (
        f"v0.3.17 未触发日志应已移除，但仍找到 {untriggered}; warnings={warnings}; "
        f"all_calls={calls}"
    )


def test_tc_b_config_store_no_log_untriggered_key():
    """TC-B：ConfigStore 不再包含 log_untriggered_enabled 配置项。

    v0.3.17 变更：log_untriggered_enabled 配置项从 DEFAULT_CONFIG 和 VALIDATORS
    中移除（未触发日志已完全删除，开关不再需要）。
    """
    from core.storage.config_store import ConfigStore

    assert "log_untriggered_enabled" not in ConfigStore.DEFAULT_CONFIG, (
        "v0.3.17：log_untriggered_enabled 应从 DEFAULT_CONFIG 移除"
    )
    assert "log_untriggered_enabled" not in ConfigStore.VALIDATORS, (
        "v0.3.17：log_untriggered_enabled 应从 VALIDATORS 移除"
    )
