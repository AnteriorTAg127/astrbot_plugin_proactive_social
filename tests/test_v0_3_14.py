"""test_v0_3_14.py —— v0.3.14 测试用例（触发词手动填充按钮 + chip 列表删减）。

测试对象：
- core/plugin/web_bridge.py → WebBridgeMixin.derive_wakeup_words_view（接口实现）
- core/plugin/web.py → post_wakeup_words_derive handler（参数校验 + 异常容错）

覆盖：
- A. derive_wakeup_words_view 强制覆盖路径（force=True）
- B. derive_wakeup_words_view 兴趣未加载返回 applied=False
- C. derive_wakeup_words_view force=False 已自定义不覆盖
- D. POST /prosocial/wakeup_words/derive handler 参数校验
- E. POST handler 异常容错
- F. derive_wakeup_words_view top_n 透传

测试策略：
- WebBridgeMixin 用 ``__new__`` 构造裸实例，仅绑定 ``_config_getter`` /
  ``_config_store`` / ``interest_mgr`` / ``_log`` 四个属性（derive_wakeup_words_view
  依赖项），不依赖宿主类 ProSocialPlugin 的其他方法。
- handler 测试用 ``build_handlers(mock_bridge)`` 取 ``post_wakeup_words_derive``，
  mock_bridge 只需实现 ``derive_wakeup_words_view``。
- 异步测试统一用 ``asyncio.run()`` 包装，不依赖 pytest-asyncio。
- core/ 包禁止 import astrbot，故无需注入 mock。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import MagicMock

# 确保插件根目录在 path
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# ======================================================================
# 辅助：mock ConfigStore + 裸 WebBridgeMixin 实例
# ======================================================================


class _MockConfigStore:
    """镜像 ConfigStore 的最小 mock，set_many 记录调用并更新 cfg。"""

    def __init__(self, cfg: dict):
        self._cfg = cfg
        self.set_many_calls: list[dict] = []
        self._fail: bool = False
        self._fail_msg: str = ""

    def set_fail(self, msg: str = "mock 失败") -> None:
        self._fail = True
        self._fail_msg = msg

    async def set_many(self, patch: dict) -> tuple[bool, str]:
        if self._fail:
            return False, self._fail_msg
        self.set_many_calls.append(dict(patch))
        self._cfg.update(patch)
        return True, ""


def _make_bridge(*, cfg: dict, interest_data=None, log=None):
    """构造 WebBridgeMixin 裸实例（绕过 __init__），绑定 4 个依赖属性。"""
    from core.plugin.web_bridge import WebBridgeMixin

    bridge = WebBridgeMixin.__new__(WebBridgeMixin)
    config_store = _MockConfigStore(cfg)

    def _config_getter() -> dict:
        return cfg

    bridge._config_getter = _config_getter
    bridge._config_store = config_store
    # interest_mgr 用 MagicMock，.get() 按 interest_data 配置
    bridge.interest_mgr = MagicMock()
    bridge.interest_mgr.get = MagicMock(return_value=interest_data)
    bridge._log = log or (lambda level, msg: None)
    return bridge


# ======================================================================
# A. derive_wakeup_words_view 强制覆盖路径（force=True）
# ======================================================================


def test_tc_a_derive_force_true_applies(mock_log, make_interest_data):
    """TC-A：force=True + 兴趣已加载 → set_many 被调用且 applied=True。

    构造：persona_text="山椒和椒黎住一起"、high_keywords=["山椒","椒黎","茶"] →
    derive_wakeup_words 返回 strong=["山椒","椒黎"], weak=["茶"]。
    即使 cfg 已有 rule_direct_wakeup_words=["foo"]，force=True 也应覆盖。
    """

    async def _run():
        cfg = {
            "persona_text": "山椒和椒黎住一起",
            "rule_direct_wakeup_words": ["foo"],  # 用户已自定义
            "rule_context_wakeup_words": [],
        }
        interest_data = make_interest_data(high_kw=["山椒", "椒黎", "茶"])
        bridge = _make_bridge(cfg=cfg, interest_data=interest_data, log=mock_log)

        result = await bridge.derive_wakeup_words_view(force=True, top_n=3)

        assert result["applied"] is True
        assert result["strong"] == ["山椒", "椒黎"]
        assert result["weak"] == ["茶"]
        assert result["high_keywords"] == ["山椒", "椒黎", "茶"]
        assert result["persona_text_len"] == len("山椒和椒黎住一起")
        # set_many 被调用一次，写入推导结果（覆盖 foo）
        assert len(bridge._config_store.set_many_calls) == 1
        patch = bridge._config_store.set_many_calls[0]
        assert patch["rule_direct_wakeup_words"] == ["山椒", "椒黎"]
        assert patch["rule_context_wakeup_words"] == ["茶"]
        # info 日志被调用
        assert mock_log.has("info", "derive_wakeup_words_view")

    asyncio.run(_run())


# ======================================================================
# B. derive_wakeup_words_view 兴趣未加载返回 applied=False
# ======================================================================


def test_tc_b_derive_interest_not_loaded(mock_log):
    """TC-B：interest_mgr.get() 返回 None → applied=False 且 error 含「未加载」。

    构造：persona_text 非空，但 interest_data=None →
    返回 {applied: False, error: "...未加载..."}，不调 set_many。
    """

    async def _run():
        cfg = {"persona_text": "任意人设", "rule_direct_wakeup_words": []}
        bridge = _make_bridge(cfg=cfg, interest_data=None, log=mock_log)

        result = await bridge.derive_wakeup_words_view(force=True, top_n=3)

        assert result["applied"] is False
        assert "未加载" in result["error"]
        assert result["strong"] == []
        assert result["weak"] == []
        assert result["persona_text_len"] == len("任意人设")
        # set_many 未被调用
        assert len(bridge._config_store.set_many_calls) == 0

    asyncio.run(_run())


# ======================================================================
# C. derive_wakeup_words_view force=False 已自定义不覆盖
# ======================================================================


def test_tc_c_derive_force_false_skips_when_customized(mock_log, make_interest_data):
    """TC-C：force=False + cfg 已有 rule_direct_wakeup_words → 不覆盖，applied=False。

    构造：rule_direct_wakeup_words=["foo"]（非空）、force=False →
    返回推导结果供预览（strong/weak），但 applied=False，set_many 未被调用。
    """

    async def _run():
        cfg = {
            "persona_text": "山椒和椒黎住一起",
            "rule_direct_wakeup_words": ["foo"],  # 用户已自定义
            "rule_context_wakeup_words": [],
        }
        interest_data = make_interest_data(high_kw=["山椒", "椒黎", "茶"])
        bridge = _make_bridge(cfg=cfg, interest_data=interest_data, log=mock_log)

        result = await bridge.derive_wakeup_words_view(force=False, top_n=3)

        assert result["applied"] is False
        # 推导结果仍返回供前端预览
        assert result["strong"] == ["山椒", "椒黎"]
        assert result["weak"] == ["茶"]
        assert "force=False" in result["error"] or "已自定义" in result["error"]
        # set_many 未被调用（不覆盖）
        assert len(bridge._config_store.set_many_calls) == 0

    asyncio.run(_run())


# ======================================================================
# D. POST /prosocial/wakeup_words/derive handler 参数校验
# ======================================================================


class _HandlerMockBridge:
    """仅实现 derive_wakeup_words_view 的 mock bridge，供 handler 测试。"""

    def __init__(self, return_value=None, raise_exc=None):
        self._return_value = return_value or {"applied": True, "strong": [], "weak": []}
        self._raise_exc = raise_exc
        self.last_force: bool | None = None
        self.last_top_n: int | None = None

    async def derive_wakeup_words_view(self, force=True, top_n=3) -> dict:
        self.last_force = force
        self.last_top_n = top_n
        if self._raise_exc is not None:
            raise self._raise_exc
        return self._return_value


def _get_derive_handler(bridge):
    """从 build_handlers 取出 post_wakeup_words_derive handler。"""
    handlers = __import__(
        "core.plugin.web", fromlist=["build_handlers"]
    ).build_handlers(bridge)
    return handlers["POST /prosocial/wakeup_words/derive"]


def test_tc_d_handler_param_validation():
    """TC-D：handler 参数校验 —— body 非 dict / force 非 bool / top_n 非整数 /
    top_n 越界 各返回 400。

    子场景：
    D1: body 为字符串 → 400 「请求体必须是 JSON 对象」
    D2: force 为字符串 → 400 「force 必须是布尔值」
    D3: top_n 为字符串 → 400 「top_n 必须是整数」
    D4: top_n=0 → 400 「top_n 必须在 1~20 之间」
    D5: top_n=21 → 400 「top_n 必须在 1~20 之间」
    D6: 合法请求 → 200 + ok=True
    """
    bridge = _HandlerMockBridge()
    handler = _get_derive_handler(bridge)

    # D1: body 非 dict
    status, body = asyncio.run(handler({}, "not-a-dict"))
    assert status == 400
    assert "请求体必须是 JSON 对象" in body["error"]

    # D2: force 非 bool
    status, body = asyncio.run(handler({}, {"force": "yes", "top_n": 3}))
    assert status == 400
    assert "force 必须是布尔值" in body["error"]

    # D3: top_n 非整数
    status, body = asyncio.run(handler({}, {"force": True, "top_n": "abc"}))
    assert status == 400
    assert "top_n 必须是整数" in body["error"]

    # D4: top_n 越界（< 1）
    status, body = asyncio.run(handler({}, {"force": True, "top_n": 0}))
    assert status == 400
    assert "top_n 必须在 1~20 之间" in body["error"]

    # D5: top_n 越界（> 20）
    status, body = asyncio.run(handler({}, {"force": True, "top_n": 21}))
    assert status == 400
    assert "top_n 必须在 1~20 之间" in body["error"]

    # D6: 合法请求（body=None 应被默认为 {}）
    status, body = asyncio.run(handler({}, None))
    assert status == 200
    assert body["ok"] is True
    # bridge.derive_wakeup_words_view 被调用，默认 force=True / top_n=3
    assert bridge.last_force is True
    assert bridge.last_top_n == 3


# ======================================================================
# E. POST handler 异常容错
# ======================================================================


def test_tc_e_handler_exception_tolerance():
    """TC-E：bridge.derive_wakeup_words_view 抛异常 → handler 返回 500。

    构造：mock bridge 的 derive_wakeup_words_view 抛 RuntimeError →
    handler 捕获并返回 (500, {ok: False, error: ...})。
    """
    bridge = _HandlerMockBridge(raise_exc=RuntimeError("mock derive 失败"))
    handler = _get_derive_handler(bridge)

    status, body = asyncio.run(handler({}, {"force": True, "top_n": 3}))
    assert status == 500
    assert "mock derive 失败" in body["error"]
    assert body["ok"] is False


# ======================================================================
# F. derive_wakeup_words_view top_n 透传
# ======================================================================


def test_tc_f_derive_top_n_passthrough(mock_log, make_interest_data):
    """TC-F：top_n=5 透传到 derive_wakeup_words，断言 strong 长度 ≤ 5。

    构造：6 个 high_keywords 全部命中 persona_text → derive_wakeup_words
    返回 strong 为前 5 个（top_n=5），weak 为剩余 1 个。
    断言 strong 长度 ≤ 5 且 set_many 收到的 patch 与之匹配。
    """

    async def _run():
        cfg = {
            "persona_text": "山椒椒黎茶天狗络启符玄",  # 全部命中
            "rule_direct_wakeup_words": [],
            "rule_context_wakeup_words": [],
        }
        high_kw = ["山椒", "椒黎", "茶", "天狗", "络启", "符玄"]
        interest_data = make_interest_data(high_kw=high_kw)
        bridge = _make_bridge(cfg=cfg, interest_data=interest_data, log=mock_log)

        result = await bridge.derive_wakeup_words_view(force=True, top_n=5)

        assert result["applied"] is True
        # strong 长度 ≤ top_n=5
        assert len(result["strong"]) <= 5
        # 6 个关键词，前 5 个入 strong，第 6 个入 weak
        assert len(result["strong"]) == 5
        assert len(result["weak"]) == 1
        # strong 是前 5 个（保持原顺序）
        assert result["strong"] == ["山椒", "椒黎", "茶", "天狗", "络启"]
        assert result["weak"] == ["符玄"]
        # set_many 被调用，patch 与推导结果一致
        assert len(bridge._config_store.set_many_calls) == 1
        patch = bridge._config_store.set_many_calls[0]
        assert len(patch["rule_direct_wakeup_words"]) == 5

    asyncio.run(_run())
