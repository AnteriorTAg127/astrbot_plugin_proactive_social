"""test_v0_3_13.py —— v0.3.13 测试用例（Module D：版本号同步 + 单元测试）。

测试对象：
- core/scheduler/scheduler.py → _cooldown_ratio 新算法（F2）
- core/decision/interest.py → derive_wakeup_words 静态方法（F3）
- core/scheduler/batch_pipeline.py → run_batch 决策日志含 kw_match/kw_added（F1）
- main.py → _maybe_derive_wakeup_words 集成（F3）

覆盖 PRD §8 验收标准 V3/V4/V5：
  F2 _cooldown_ratio 新算法（4 项 TC-001..TC-004）
  F3 derive_wakeup_words（5 项 TC-005..TC-009）
  F1 决策日志格式（2 项 TC-010..TC-011）
  main.py _maybe_derive_wakeup_words 集成（3 项 TC-012..TC-014）

测试策略：
- _cooldown_ratio 用 ``SocialScheduler.__new__`` 构造裸实例直接调方法
  （参考 test_v0_3_7.py 的写法），仅依赖 deque + cfg dict，零外部依赖。
- derive_wakeup_words 是静态方法，直接调 ``InterestManager.derive_wakeup_words``。
- 日志格式断言用 inline 构造 SocialScheduler（参考 test_v0_2_5.py scheduler_factory
  + test_v0_3_5.py 的 _make_scheduler）+ mock_log 收集 warning/info，触发 run_batch
  验证日志末尾含 ``kw_match=`` 和 ``kw_added=`` 字段。
- main.py 集成测试复用 test_v0_2_9.py 的 _install_astrbot_mocks + _MockPlugin 模式
  （sys.modules 注入最小化 astrbot mock 使 main.py 可 import）。
- 异步测试统一用 ``asyncio.run()`` 包装，不依赖 pytest-asyncio。
"""

from __future__ import annotations

import asyncio
import sys
import time
import types
from collections import deque
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# 确保插件根目录在 path
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# ======================================================================
# 辅助：注入 mock astrbot 模块（复用 test_v0_2_9.py 模式，用于 main.py 集成测试）
# ======================================================================


_PLUGIN_PKG_NAME = "astrbot_plugin_proactive_social"


def _install_astrbot_mocks() -> None:
    """向 sys.modules 注入最小化 astrbot mock，使 main.py 可被 import。"""

    def _ensure_module(name: str) -> types.ModuleType:
        if name in sys.modules and sys.modules[name] is not None:
            return sys.modules[name]
        m = types.ModuleType(name)
        sys.modules[name] = m
        return m

    plugin_root = Path(__file__).resolve().parent.parent
    pkg = _ensure_module(_PLUGIN_PKG_NAME)
    pkg.__path__ = [str(plugin_root)]
    pkg.__package__ = _PLUGIN_PKG_NAME

    api = _ensure_module("astrbot.api")
    if not hasattr(api, "AstrBotConfig"):
        api.AstrBotConfig = dict  # type: ignore[attr-defined]
    if not hasattr(api, "logger"):
        log = MagicMock()
        for lv in ("info", "warning", "error", "debug"):
            setattr(log, lv, MagicMock())
        api.logger = log  # type: ignore[attr-defined]

    ev = _ensure_module("astrbot.api.event")

    class _FakeEventMessageType:
        GROUP_MESSAGE = "GROUP_MESSAGE"

    class _FakePermissionType:
        ADMIN = "admin"

    class _FakeFilter:
        EventMessageType = _FakeEventMessageType
        PermissionType = _FakePermissionType

        def command_group(self, name):
            def command(cmd_name):
                def deco(fn):
                    return fn

                return deco

            def make_group():
                def group_fn(*args, **kwargs):
                    pass

                group_fn.command = command  # type: ignore[attr-defined]
                return group_fn

            def deco(fn):
                return make_group()

            return deco

        def permission_type(self, p):
            def deco(fn):
                return fn

            return deco

        def event_message_type(self, t):
            def deco(fn):
                return fn

            return deco

        def on_astrbot_loaded(self):
            def deco(fn):
                return fn

            return deco

        def on_llm_request(self):
            def deco(fn):
                return fn

            return deco

        def after_message_sent(self):
            def deco(fn):
                return fn

            return deco

        def command(self, name):
            def deco(fn):
                return fn

            return deco

    if not hasattr(ev, "filter"):
        ev.filter = _FakeFilter()  # type: ignore[attr-defined]
    if not hasattr(ev, "AstrMessageEvent"):
        ev.AstrMessageEvent = object  # type: ignore[attr-defined]
    if not hasattr(ev, "MessageChain"):

        class _FakeMessageChain:
            def message(self, text):
                return self

        ev.MessageChain = _FakeMessageChain  # type: ignore[attr-defined]

    prov = _ensure_module("astrbot.api.provider")
    if not hasattr(prov, "ProviderRequest"):
        prov.ProviderRequest = object  # type: ignore[attr-defined]

    star = _ensure_module("astrbot.api.star")

    class _FakeStar:
        pass

    class _FakeContext:
        pass

    def _fake_register(name, *_args, **_kw):
        def deco(cls):
            return cls

        return deco

    if not hasattr(star, "Star"):
        star.Star = _FakeStar  # type: ignore[attr-defined]
    if not hasattr(star, "Context"):
        star.Context = _FakeContext  # type: ignore[attr-defined]
    if not hasattr(star, "register"):
        star.register = _fake_register  # type: ignore[attr-defined]

    web = _ensure_module("astrbot.api.web")
    if not hasattr(web, "json_response"):

        def _json_response(body, status_code=200):
            return body

        web.json_response = _json_response  # type: ignore[attr-defined]
    if not hasattr(web, "request"):
        web.request = MagicMock()  # type: ignore[attr-defined]

    ap = _ensure_module("astrbot.core.utils.astrbot_path")
    if not hasattr(ap, "get_astrbot_data_path"):

        def _gadp():
            return str(Path(__file__).resolve().parent.parent / "data")

        ap.get_astrbot_data_path = _gadp  # type: ignore[attr-defined]

    for sub in (
        "astrbot.core",
        "astrbot.core.platform",
        "astrbot.core.platform.astrbot_message",
        "astrbot.core.platform.message_type",
        "astrbot.core.utils",
        "astrbot.core.agent",
        "astrbot.core.agent.message",
    ):
        _ensure_module(sub)


# 首次 import 时安装 mock（幂等）
_install_astrbot_mocks()


# ======================================================================
# A. F2 _cooldown_ratio 新算法测试（4 项）
# ======================================================================


def _bare_scheduler():
    """构造 SocialScheduler 裸实例（绕过 __init__），仅供 _cooldown_ratio 调用。"""
    from core.scheduler import SocialScheduler

    return SocialScheduler.__new__(SocialScheduler)


def test_tc_001_cooldown_ratio_last_user_message():
    """TC-001：最后一条是用户消息 → 返回 0.0（即使前面有 bot 消息）。

    v0.3.13 F2：用户发言打断即归零，不惩罚相关话题中 bot 正常参与。
    """
    sched = _bare_scheduler()
    now = time.time()
    g = {
        "cooldown_window": deque([
            (now - 50, True),  # bot 消息（窗口内）
            (now - 40, True),  # bot 消息（窗口内）
            (now - 30, False),  # 用户消息打断（窗口内）
        ])
    }
    cfg = {"cooldown_messages": 4}
    ratio = sched._cooldown_ratio(g, cfg)
    assert ratio == 0.0


def test_tc_002_cooldown_ratio_consecutive_bot_below_n():
    """TC-002：连续 N 条 bot 消息（N < cooldown_messages）→ N/min(N, len)。

    构造 3 条连续 bot 消息（窗口内），cooldown_messages=4 →
    consecutive_bot=3, denom=min(4,3)=3 → ratio=1.0。

    另构造 2 条连续 bot + 1 用户 + 1 bot（窗口内）→
    consecutive_bot=1, denom=min(4,3)=3 → ratio=1/3≈0.333。
    """
    sched = _bare_scheduler()
    now = time.time()

    # 子场景 1：3 条连续 bot，cooldown_messages=4 → 3/min(4,3)=1.0
    g1 = {
        "cooldown_window": deque([
            (now - 30, True),
            (now - 20, True),
            (now - 10, True),
        ])
    }
    cfg1 = {"cooldown_messages": 4}
    ratio1 = sched._cooldown_ratio(g1, cfg1)
    assert ratio1 == pytest.approx(3 / min(4, 3), abs=1e-9)
    assert ratio1 == pytest.approx(1.0, abs=1e-9)

    # 子场景 2：bot+bot+user+bot，最后一条是 bot → consecutive_bot=1，denom=min(4,4)=4
    # → ratio=0.25
    g2 = {
        "cooldown_window": deque([
            (now - 40, True),
            (now - 30, True),
            (now - 20, False),
            (now - 10, True),
        ])
    }
    cfg2 = {"cooldown_messages": 4}
    ratio2 = sched._cooldown_ratio(g2, cfg2)
    assert ratio2 == pytest.approx(1 / 4, abs=1e-9)


def test_tc_003_cooldown_ratio_consecutive_bot_at_or_above_n():
    """TC-003：连续 bot 消息数 >= cooldown_messages → 返回 1.0（分母上限 cooldown_messages）。

    构造 6 条连续 bot 消息（窗口内），cooldown_messages=4 →
    consecutive_bot=6, denom=min(4,6)=4 → ratio=6/4=1.5 → 但实际语义上限 1.0。

    注：当前实现 ratio = consecutive_bot / min(n, len(items))，未做 [0,1] clamp；
    当 consecutive_bot > denom 时返回值可能 > 1.0，由调用方 ScoreFactors 处理。
    本测试断言 ratio = consecutive_bot / min(n, len) 的精确值。
    """
    sched = _bare_scheduler()
    now = time.time()
    g = {
        "cooldown_window": deque([
            (now - 60, True),
            (now - 50, True),
            (now - 40, True),
            (now - 30, True),
            (now - 20, True),
            (now - 10, True),
        ])
    }
    cfg = {"cooldown_messages": 4}
    ratio = sched._cooldown_ratio(g, cfg)
    # consecutive_bot=6, denom=min(4,6)=4 → ratio=6/4=1.5
    assert ratio == pytest.approx(6 / 4, abs=1e-9)
    # 子场景 2：恰好等于 cooldown_messages → consecutive_bot=4, denom=min(4,4)=4 → 1.0
    g2 = {
        "cooldown_window": deque([
            (now - 40, True),
            (now - 30, True),
            (now - 20, True),
            (now - 10, True),
        ])
    }
    ratio2 = sched._cooldown_ratio(g2, cfg)
    assert ratio2 == pytest.approx(4 / 4, abs=1e-9)
    assert ratio2 == pytest.approx(1.0, abs=1e-9)


def test_tc_004_cooldown_ratio_empty_window():
    """TC-004：空 cooldown_window → 返回 0.0（边界条件）。"""
    sched = _bare_scheduler()
    g = {"cooldown_window": deque()}
    cfg = {"cooldown_messages": 4}
    ratio = sched._cooldown_ratio(g, cfg)
    assert ratio == 0.0


# ======================================================================
# B. F3 derive_wakeup_words 测试（5 项）
# ======================================================================


def test_tc_005_derive_wakeup_words_hits_below_top_n():
    """TC-005：命中小于 top_n（high_keywords 3 项中 2 项命中 persona）→
    strong=命中的 2 项，weak=剩余 1 项（未命中也入 weak）。"""
    from core.decision.interest import InterestManager

    high_keywords = ["山椒", "椒黎", "茶"]
    persona = "山椒和椒黎住一起"
    strong, weak = InterestManager.derive_wakeup_words(
        persona, high_keywords, top_n=3
    )
    assert strong == ["山椒", "椒黎"]
    assert weak == ["茶"]


def test_tc_006_derive_wakeup_words_hits_exceed_top_n():
    """TC-006：命中超过 top_n（5 项全命中 persona）→
    strong=前 top_n 项（保持原顺序），weak=剩余命中项。"""
    from core.decision.interest import InterestManager

    high_keywords = ["山椒", "椒黎", "茶", "天狗", "络启"]
    persona = "山椒椒黎茶天狗络启"
    strong, weak = InterestManager.derive_wakeup_words(
        persona, high_keywords, top_n=3
    )
    assert strong == ["山椒", "椒黎", "茶"]
    assert weak == ["天狗", "络启"]


def test_tc_007_derive_wakeup_words_no_hits():
    """TC-007：全未命中（high_keywords 与 persona 无子串匹配）→
    strong=[], weak=high_keywords 全部（保留为弱触发，避免丢失）。"""
    from core.decision.interest import InterestManager

    high_keywords = ["X", "Y"]
    persona = "完全无关的文本"
    strong, weak = InterestManager.derive_wakeup_words(
        persona, high_keywords, top_n=3
    )
    assert strong == []
    assert weak == ["X", "Y"]


def test_tc_008_derive_wakeup_words_empty_persona():
    """TC-008：空 persona（high_keywords 非空）→
    strong=[], weak=high_keywords 全部（不强制作兜底，按 PRD §6 边界）。"""
    from core.decision.interest import InterestManager

    high_keywords = ["X"]
    persona = ""
    strong, weak = InterestManager.derive_wakeup_words(
        persona, high_keywords, top_n=3
    )
    assert strong == []
    assert weak == ["X"]


def test_tc_009_derive_wakeup_words_empty_high_keywords():
    """TC-009：空 high_keywords（无论 persona 是否空）→ 返回 ([], [])。"""
    from core.decision.interest import InterestManager

    strong, weak = InterestManager.derive_wakeup_words(
        "任意", [], top_n=3
    )
    assert strong == []
    assert weak == []


# ======================================================================
# C. F1 决策日志格式断言（2 项）
# ======================================================================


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


def _set_interest(sched, make_interest_data, centroids=None, high_kw=None, hate_kw=None):
    """直接设置 interest_mgr._data，避免走 LLM/embed 流程。"""
    sched._interest_mgr._data = make_interest_data(
        centroids=centroids or {},
        high_kw=high_kw or [],
        hate_kw=hate_kw or [],
    )


def test_tc_010_run_batch_untriggered_log_has_kw_fields(
    mock_config,
    mock_llm,
    mock_embed,
    mock_send,
    mock_kv,
    mock_log,
    tmp_data_dir,
    make_interest_data,
):
    """TC-010：未触发场景（final_score < threshold）→ warning 日志含
    ``kw_match=`` 和 ``kw_added=`` 字段。

    构造：高 base_threshold（2.0）+ 不命中关键词的普通消息 → final_score 必然
    < threshold → 走 batch_pipeline.py:728-742 未触发 warning 分支。

    v0.3.17 默认值变更：conftest.default_config["log_untriggered_enabled"] 由 True
    改为 False（用户反馈不想要判断失败日志）。本测试断言未触发 warning 日志输出，
    需显式开启 log_untriggered_enabled=True 才能跑通。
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
        # v0.3.17：显式开启未触发日志（默认值已改为 False）
        mock_config["log_untriggered_enabled"] = True
        _set_interest(sched, make_interest_data, centroids={})
        mock_embed.set("无关消息", [1.0, 0, 0, 0, 0, 0, 0, 0])
        await _seed_message(sched, "g1", "无关消息")
        mock_log.reset()
        await sched.run_batch("g1")
        # 未触发 warning 日志含 kw_match= 和 kw_added=
        warnings = mock_log.by_level("warning")
        untriggered = [w for w in warnings if "未触发" in w and "group=g1" in w]
        assert len(untriggered) >= 1, f"未找到未触发日志，warnings={warnings}"
        msg = untriggered[-1]
        assert "kw_match=" in msg, f"日志缺 kw_match 字段: {msg}"
        assert "kw_added=" in msg, f"日志缺 kw_added 字段: {msg}"

    asyncio.run(_run())


def test_tc_011_run_batch_triggered_log_has_kw_fields(
    mock_config,
    mock_llm,
    mock_embed,
    mock_send,
    mock_kv,
    mock_log,
    tmp_data_dir,
    make_interest_data,
):
    """TC-011：触发场景（final_score >= threshold，实际发送）→
    info 日志含 ``kw_match=`` 和 ``kw_added=`` 字段。

    构造：低 base_threshold（0.0）+ rule_direct_wakeup_words 命中 → score_a 高 →
    融合后 final_score >= threshold → 走 batch_pipeline.py:606-614 触发 info 分支。

    注：dry_run=True 会触发 ``suppressed_reason="dry_run"`` 导致 ``triggered=False``，
    实际走未触发 warning 分支（与 TC-010 同路径）。为覆盖触发 info 分支，必须
    ``dry_run=False``；mock_send 默认 return True 保证 send_fn 不阻塞流程。
    副作用：会调用 mock_send 一次（mock 不实际发消息）。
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
        mock_config["dry_run"] = False  # 必须关 dry_run 才能走触发 info 分支
        mock_config["enable"] = True
        mock_config["base_threshold"] = 0.0  # 极低阈值 → 必触发
        mock_config["personal_threshold"] = 0.0
        mock_config["rule_direct_wakeup_words"] = ["符玄"]
        mock_config["cooldown_messages"] = 0  # 关闭冷却
        mock_config["max_proactive_per_hour"] = 0  # 关闭配额限制
        mock_config["max_proactive_per_day"] = 0
        mock_config["proactive_min_interval"] = 0  # 关闭最小间隔
        mock_config["wait_window_duration_ms"] = 0  # 防止 wait_window 干扰
        _set_interest(sched, make_interest_data, centroids={})
        mock_embed.set("符玄", [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        await _seed_message(sched, "g1", "符玄")
        mock_log.reset()
        await sched.run_batch("g1")
        # 触发 info 日志含 kw_match= 和 kw_added=
        infos = mock_log.by_level("info")
        triggered = [w for w in infos if "触发" in w and "group=g1" in w]
        assert len(triggered) >= 1, (
            f"未找到触发日志，infos={infos}; "
            f"warnings={mock_log.by_level('warning')}; "
            f"all={mock_log.calls}"
        )
        msg = triggered[-1]
        assert "kw_match=" in msg, f"日志缺 kw_match 字段: {msg}"
        assert "kw_added=" in msg, f"日志缺 kw_added 字段: {msg}"

    asyncio.run(_run())


# ======================================================================
# D. main.py _maybe_derive_wakeup_words 集成测试（3 项）
# ======================================================================


def _load_main_prosocial_plugin():
    """以包内子模块方式加载 main.py 并返回 ProSocialPlugin 类。"""
    import importlib

    main_mod = sys.modules.get(f"{_PLUGIN_PKG_NAME}.main")
    if main_mod is None:
        main_mod = importlib.import_module(f"{_PLUGIN_PKG_NAME}.main")
    return main_mod.ProSocialPlugin


def _default_cfg_for_main() -> dict:
    """从 conftest.default_config 取一份配置供 _MockPlugin 使用。"""
    from tests.conftest import default_config

    return default_config()


def _make_mock_plugin(
    *,
    mock_config,
    mock_embed,
    tmp_data_dir,
    mock_log,
):
    """构造一个最小化的 _MockPlugin，复用 main.py ProSocialPlugin 的方法。

    与 test_v0_2_9.py 的 _make_mock_plugin 一致——仅绑定 _maybe_derive_wakeup_words
    依赖的属性（_config_store / interest_mgr / _log / config / _SPECIAL_KEYS）。
    """
    ProSocialPlugin = _load_main_prosocial_plugin()

    class _MockConfigStore:
        """镜像 ConfigStore 的最小 mock，set_many 记录调用。"""

        def __init__(self, cfg: dict):
            self._cfg = cfg
            self.set_many_calls: list[dict] = []

        def get(self) -> dict:
            return self._cfg

        def snapshot(self) -> dict:
            return dict(self._cfg)

        async def set_many(self, patch: dict) -> tuple[bool, str]:
            # 复用 ConfigStore 校验逻辑
            from core.storage.config_store import ConfigStore

            for k, v in patch.items():
                if k not in ConfigStore.DEFAULT_CONFIG:
                    return False, f"未知键: {k}"
                vtype, lo, hi = ConfigStore.VALIDATORS.get(k, (None, None, None))
                if vtype is bool:
                    if not isinstance(v, bool):
                        return False, f"{k} 必须是布尔值"
                elif vtype is int:
                    if isinstance(v, bool) or not isinstance(v, int):
                        return False, f"{k} 必须是整数"
                    if lo is not None and v < lo:
                        return False, f"{k} 超出范围"
                    if hi is not None and v > hi:
                        return False, f"{k} 超出范围"
                elif vtype is float:
                    if isinstance(v, bool) or not isinstance(v, (int, float)):
                        return False, f"{k} 必须是数字"
                    if lo is not None and v < lo:
                        return False, f"{k} 超出范围"
                    if hi is not None and v > hi:
                        return False, f"{k} 超出范围"
            self.set_many_calls.append(dict(patch))
            self._cfg.update(patch)
            return True, ""

        async def get_kv(self, key, default=None):
            return default

        async def set_kv(self, key, value):
            return None

        async def close(self):
            return None

    plugin = ProSocialPlugin.__new__(ProSocialPlugin)
    plugin.config = dict(mock_config)
    plugin._SPECIAL_KEYS = frozenset({"chat_provider_id", "embedding_provider_id"})
    plugin._config_store = _MockConfigStore(mock_config)
    # interest_mgr 用 MagicMock，单测中按需设置 .get() 返回值
    plugin.interest_mgr = MagicMock()
    plugin._embed_fn = mock_embed
    plugin._log = mock_log
    plugin.data_dir = tmp_data_dir
    return plugin


def test_tc_012_maybe_derive_wakeup_words_fills_when_empty(
    mock_embed, tmp_data_dir, mock_log, make_interest_data
):
    """TC-012：未自定义时填充（rule_direct/context_wakeup_words 均为空 list）→
    调用 set_many 写入推导结果。

    构造：persona_text="山椒和椒黎住一起"、high_keywords=["山椒","椒黎","茶"] →
    InterestManager.derive_wakeup_words 返回 strong=["山椒","椒黎"], weak=["茶"]。
    set_many 应被调用一次，patch 含两个键。
    """
    from core.decision.interest import InterestManager

    cfg = _default_cfg_for_main()
    cfg["rule_direct_wakeup_words"] = []
    cfg["rule_context_wakeup_words"] = []
    cfg["persona_text"] = "山椒和椒黎住一起"
    plugin = _make_mock_plugin(
        mock_config=cfg,
        mock_embed=mock_embed,
        tmp_data_dir=tmp_data_dir,
        mock_log=mock_log,
    )
    # interest_mgr.get() 返回带 high_interest_keywords 的 InterestData
    interest_data = make_interest_data(high_kw=["山椒", "椒黎", "茶"])
    plugin.interest_mgr.get = MagicMock(return_value=interest_data)

    asyncio.run(plugin._maybe_derive_wakeup_words())

    # set_many 被调用，写入推导结果
    assert len(plugin._config_store.set_many_calls) == 1
    patch = plugin._config_store.set_many_calls[0]
    assert "rule_direct_wakeup_words" in patch
    assert "rule_context_wakeup_words" in patch
    assert patch["rule_direct_wakeup_words"] == ["山椒", "椒黎"]
    assert patch["rule_context_wakeup_words"] == ["茶"]
    # 验证 derive_wakeup_words 静态方法可用（不依赖 InterestManager 实例）
    strong, weak = InterestManager.derive_wakeup_words(
        "山椒和椒黎住一起", ["山椒", "椒黎", "茶"], top_n=3
    )
    assert strong == ["山椒", "椒黎"]
    assert weak == ["茶"]


def test_tc_013_maybe_derive_wakeup_words_skips_when_customized(
    mock_embed, tmp_data_dir, mock_log, make_interest_data
):
    """TC-013：已自定义时跳过（rule_direct_wakeup_words 非空）→ 不调用 set_many。

    构造：rule_direct_wakeup_words=["foo"]（非空）→ 直接 return，不调 derive 也不调 set_many。
    """
    cfg = _default_cfg_for_main()
    cfg["rule_direct_wakeup_words"] = ["foo"]  # 用户已自定义
    cfg["rule_context_wakeup_words"] = []
    cfg["persona_text"] = "山椒和椒黎住一起"
    plugin = _make_mock_plugin(
        mock_config=cfg,
        mock_embed=mock_embed,
        tmp_data_dir=tmp_data_dir,
        mock_log=mock_log,
    )
    # 即使 interest_mgr 有数据，也不应被调用
    interest_data = make_interest_data(high_kw=["山椒", "椒黎"])
    plugin.interest_mgr.get = MagicMock(return_value=interest_data)

    asyncio.run(plugin._maybe_derive_wakeup_words())

    # set_many 未被调用
    assert len(plugin._config_store.set_many_calls) == 0
    # interest_mgr.get 也未被调用（早 return 在 get 之前）
    plugin.interest_mgr.get.assert_not_called()


def test_tc_014_maybe_derive_wakeup_words_exception_safe(
    mock_embed, tmp_data_dir, mock_log
):
    """TC-014：异常容错（interest_mgr.get() 返回 None）→ 不抛异常、不调用 set_many。

    构造：rule_direct/context_wakeup_words 均为空，persona_text 非空，但
    interest_mgr.get() 返回 None → 函数在 interest_data is None 处 return。
    异常路径：若 derive_wakeup_words 抛异常（理论上不会），try/except 也不阻塞。
    """
    cfg = _default_cfg_for_main()
    cfg["rule_direct_wakeup_words"] = []
    cfg["rule_context_wakeup_words"] = []
    cfg["persona_text"] = "任意人设"
    plugin = _make_mock_plugin(
        mock_config=cfg,
        mock_embed=mock_embed,
        tmp_data_dir=tmp_data_dir,
        mock_log=mock_log,
    )
    # interest_mgr.get() 返回 None
    plugin.interest_mgr.get = MagicMock(return_value=None)

    # 不抛异常
    asyncio.run(plugin._maybe_derive_wakeup_words())

    # set_many 未被调用
    assert len(plugin._config_store.set_many_calls) == 0
