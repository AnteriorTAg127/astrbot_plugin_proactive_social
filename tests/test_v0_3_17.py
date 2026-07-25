"""test_v0_3_17.py —— v0.3.17 测试用例。

覆盖：
- A. ConfigStore 不再含 log_untriggered_enabled（v0.3.17 增量：未触发日志完全移除）
- B. on_llm_request 钩子 prosocial: 前缀 msg_id 丢失 hint 时打 warning
- C. on_llm_request 钩子成功注入 hint 时打 info
- D. on_llm_request 钩子非 prosocial 消息无 hint 不打日志
- E. SPECIAL_KEYS 含 summary_provider_id（v0.3.17 主/副模型分离）
- F. summary_llm_fn 留空时回退主模型 chat_provider_id
- G. summary_llm_fn 非空时用副模型 summary_provider_id

测试策略：
- TC-A 直接断言 ConfigStore.DEFAULT_CONFIG 默认值。
- TC-B/C/D 复用 test_v0_3_13.py 的 _install_astrbot_mocks + ProSocialPlugin.__new__
  模式（sys.modules 注入最小化 astrbot mock 使 main.py 可 import），构造裸实例
  绑定 _log / _pending_hints 后调用 on_llm_request。TextPart 用 MagicMock 注入到
  astrbot.core.agent.message 模块。
- 异步测试统一用 ``asyncio.run()`` 包装，不依赖 pytest-asyncio。
"""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

# 确保插件根目录在 path
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# ======================================================================
# 辅助：注入 mock astrbot 模块（复用 test_v0_3_13.py / test_v0_2_9.py 模式）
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

    # astrbot.core.agent.message.TextPart：on_llm_request 内部延迟 import 用
    agent_msg = _ensure_module("astrbot.core.agent.message")
    if not hasattr(agent_msg, "TextPart"):

        class _FakeTextPart:
            """模拟 astrbot.core.agent.message.TextPart。

            on_llm_request 中调用 ``TextPart(text=...)`` 后立刻调用
            ``part.mark_as_temp()``（v4.24.0+ 标记为临时内容）。
            本 mock 记录 text 便于断言，mark_as_temp 为 no-op。
            """

            def __init__(self, text: str = ""):
                self.text = text

            def mark_as_temp(self) -> None:
                pass

        agent_msg.TextPart = _FakeTextPart  # type: ignore[attr-defined]

    for sub in (
        "astrbot.core",
        "astrbot.core.platform",
        "astrbot.core.platform.astrbot_message",
        "astrbot.core.platform.message_type",
        "astrbot.core.utils",
        "astrbot.core.agent",
    ):
        _ensure_module(sub)


# 首次 import 时安装 mock（幂等）
_install_astrbot_mocks()


# ======================================================================
# 辅助：加载 main.ProSocialPlugin 并构造裸实例
# ======================================================================


def _load_main_prosocial_plugin():
    """以包内子模块方式加载 main.py 并返回 ProSocialPlugin 类。"""
    import importlib

    main_mod = sys.modules.get(f"{_PLUGIN_PKG_NAME}.main")
    if main_mod is None:
        main_mod = importlib.import_module(f"{_PLUGIN_PKG_NAME}.main")
    return main_mod.ProSocialPlugin


def _make_bare_plugin(mock_log):
    """构造 ProSocialPlugin 裸实例（绕过 __init__），绑定 on_llm_request 依赖。

    仅绑定 _log 和 _pending_hints——on_llm_request 不读其他属性。
    """
    ProSocialPlugin = _load_main_prosocial_plugin()
    plugin = ProSocialPlugin.__new__(ProSocialPlugin)
    plugin._log = mock_log
    plugin._pending_hints = {}
    return plugin


def _make_event(msg_id: str):
    """构造最小化 event mock：event.message_obj.message_id = msg_id。"""
    event = MagicMock()
    event.message_obj.message_id = msg_id
    return event


def _make_req():
    """构造最小化 req mock：req.extra_user_content_parts = []。"""
    req = MagicMock()
    req.extra_user_content_parts = []
    return req


# ======================================================================
# A. ConfigStore.DEFAULT_CONFIG["log_untriggered_enabled"] 默认值
# ======================================================================


def test_tc_a_log_untriggered_default_false():
    """TC-A：log_untriggered_enabled 已从 ConfigStore 移除（v0.3.17 增量）。"""
    from core.storage.config_store import ConfigStore

    # v0.3.17 增量：未触发 warning 日志完全移除，配置项也一并移除
    assert "log_untriggered_enabled" not in ConfigStore.DEFAULT_CONFIG, (
        "v0.3.17：log_untriggered_enabled 应从 DEFAULT_CONFIG 移除（未触发日志已删除）"
    )
    assert "log_untriggered_enabled" not in ConfigStore.VALIDATORS, (
        "v0.3.17：log_untriggered_enabled 应从 VALIDATORS 移除"
    )


# ======================================================================
# B. on_llm_request：prosocial: 前缀 msg_id 丢失 hint → warning
# ======================================================================


def test_tc_b_on_llm_request_prosocial_hint_missing_warns(mock_log):
    """TC-B：prosocial: 前缀 msg_id 丢失 hint 时打 warning。

    构造：_pending_hints 为空 dict，msg_id="prosocial:test123"。
    断言：_log 被以 "warning" 级别调用且消息含 "hint 丢失"。
    """
    plugin = _make_bare_plugin(mock_log)
    event = _make_event("prosocial:test123")
    req = _make_req()

    asyncio.run(plugin.on_llm_request(event, req))

    # 不应有 part 被追加（hint 丢失）
    assert req.extra_user_content_parts == [], (
        "hint 丢失时不应向 req.extra_user_content_parts 追加任何内容"
    )
    # 应有 warning 日志且含 "hint 丢失"
    warnings = mock_log.by_level("warning")
    assert any("hint 丢失" in msg for msg in warnings), (
        f"prosocial: 前缀 msg_id 丢失 hint 应打 warning 含 'hint 丢失'，"
        f"warnings={warnings}; all_calls={mock_log.calls}"
    )
    # 应含 msg_id
    assert any("prosocial:test123" in msg for msg in warnings), (
        f"warning 日志应含 msg_id='prosocial:test123'，warnings={warnings}"
    )


# ======================================================================
# C. on_llm_request：成功注入 hint → info
# ======================================================================


def test_tc_c_on_llm_request_hint_injected_info(mock_log):
    """TC-C：成功注入 hint 时打 info。

    构造：_pending_hints = {"prosocial:test123": "测试提示"}，
    msg_id="prosocial:test123"。
    断言：_log 被以 "info" 级别调用且消息含 "hint 已注入"，
    且 req.extra_user_content_parts 被追加一个 part。
    """
    plugin = _make_bare_plugin(mock_log)
    plugin._pending_hints = {"prosocial:test123": "测试提示"}
    event = _make_event("prosocial:test123")
    req = _make_req()

    asyncio.run(plugin.on_llm_request(event, req))

    # 应有 part 被追加
    assert len(req.extra_user_content_parts) == 1, (
        "成功注入 hint 应向 req.extra_user_content_parts 追加一个 part"
    )
    part = req.extra_user_content_parts[0]
    # TextPart(text=...) 中应含 hint 内容
    assert "测试提示" in getattr(part, "text", ""), (
        f"追加的 part.text 应含 hint 内容，实际 text={getattr(part, 'text', None)!r}"
    )
    # _pending_hints 应被 pop（不再含此键）
    assert "prosocial:test123" not in plugin._pending_hints, (
        "成功注入后 _pending_hints 中对应 msg_id 应被 pop 删除"
    )
    # 应有 info 日志且含 "hint 已注入"
    infos = mock_log.by_level("info")
    assert any("hint 已注入" in msg for msg in infos), (
        f"成功注入 hint 应打 info 含 'hint 已注入'，"
        f"infos={infos}; all_calls={mock_log.calls}"
    )
    # 应含 hint_len 信息
    assert any("hint_len=" in msg for msg in infos), (
        f"info 日志应含 'hint_len=' 字段，infos={infos}"
    )


# ======================================================================
# D. on_llm_request：非 prosocial 消息无 hint → 不打日志
# ======================================================================


def test_tc_d_on_llm_request_non_prosocial_no_log(mock_log):
    """TC-D：非 prosocial 消息无 hint 不打日志。

    构造：_pending_hints 为空 dict，msg_id="normal_msg_id"（无 prosocial: 前缀）。
    断言：_log 未被调用，req.extra_user_content_parts 仍为空。
    """
    plugin = _make_bare_plugin(mock_log)
    event = _make_event("normal_msg_id")
    req = _make_req()

    asyncio.run(plugin.on_llm_request(event, req))

    # 不应有 part 被追加
    assert req.extra_user_content_parts == [], (
        "非 prosocial 消息无 hint 时不应向 req.extra_user_content_parts 追加任何内容"
    )
    # _log 不应被调用
    assert mock_log.call_count == 0, (
        f"非 prosocial 消息无 hint 时不应打任何日志，实际 calls={mock_log.calls}"
    )


# ======================================================================
# E. SPECIAL_KEYS 含 summary_provider_id（v0.3.17 主模型/副模型分离）
# ======================================================================


def test_tc_e_special_keys_contains_summary_provider_id():
    """TC-E：SPECIAL_KEYS 含 summary_provider_id（v0.3.17）。

    断言 ConfigStore.SPECIAL_KEYS frozenset 包含 "summary_provider_id"，
    保证该键由 AstrBotConfig 原生承载，不走 ConfigStore.set_many。
    """
    from core.storage.config_store import SPECIAL_KEYS

    assert "summary_provider_id" in SPECIAL_KEYS, (
        f"v0.3.17：SPECIAL_KEYS 应含 'summary_provider_id'，实际 SPECIAL_KEYS={SPECIAL_KEYS}"
    )


# ======================================================================
# F. summary_llm_fn：summary_provider_id 为空时回退 chat_provider_id
# ======================================================================


def test_tc_f_summary_llm_fn_falls_back_to_chat_provider_when_empty(mock_log):
    """TC-F：summary_provider_id 为空时 summary_llm_fn 回退 chat_provider_id。

    构造：config = {"summary_provider_id": "", "chat_provider_id": "main-prov"}，
    mock context.llm_generate 返回固定 completion_text。
    断言：llm_generate 被以 chat_provider_id="main-prov"（主模型）调用。
    """
    from unittest.mock import AsyncMock

    ProSocialPlugin = _load_main_prosocial_plugin()
    plugin = ProSocialPlugin.__new__(ProSocialPlugin)
    plugin._log = mock_log
    plugin.config = {"summary_provider_id": "", "chat_provider_id": "main-prov"}
    mock_resp = types.SimpleNamespace(completion_text="摘要内容")
    plugin.context = types.SimpleNamespace(
        llm_generate=AsyncMock(return_value=mock_resp)
    )

    summary_llm_fn = plugin._make_summary_llm_fn()
    result = asyncio.run(summary_llm_fn("test prompt"))

    assert result == "摘要内容", (
        f"summary_llm_fn 应返回 completion_text，实际 result={result!r}"
    )
    plugin.context.llm_generate.assert_awaited_once()
    call_kwargs = plugin.context.llm_generate.await_args.kwargs
    assert call_kwargs.get("chat_provider_id") == "main-prov", (
        f"summary_provider_id 为空时应回退到 chat_provider_id='main-prov'，"
        f"实际 call_kwargs={call_kwargs}"
    )


# ======================================================================
# G. summary_llm_fn：summary_provider_id 非空时用副模型
# ======================================================================


def test_tc_g_summary_llm_fn_uses_summary_provider_when_set(mock_log):
    """TC-G：summary_provider_id 非空时 summary_llm_fn 用副模型。

    构造：config = {"summary_provider_id": "cheap-prov", "chat_provider_id": "main-prov"}，
    mock context.llm_generate 返回固定 completion_text。
    断言：llm_generate 被以 chat_provider_id="cheap-prov"（副模型）调用。
    """
    from unittest.mock import AsyncMock

    ProSocialPlugin = _load_main_prosocial_plugin()
    plugin = ProSocialPlugin.__new__(ProSocialPlugin)
    plugin._log = mock_log
    plugin.config = {
        "summary_provider_id": "cheap-prov",
        "chat_provider_id": "main-prov",
    }
    mock_resp = types.SimpleNamespace(completion_text="副模型摘要")
    plugin.context = types.SimpleNamespace(
        llm_generate=AsyncMock(return_value=mock_resp)
    )

    summary_llm_fn = plugin._make_summary_llm_fn()
    result = asyncio.run(summary_llm_fn("test prompt"))

    assert result == "副模型摘要", (
        f"summary_llm_fn 应返回 completion_text，实际 result={result!r}"
    )
    plugin.context.llm_generate.assert_awaited_once()
    call_kwargs = plugin.context.llm_generate.await_args.kwargs
    assert call_kwargs.get("chat_provider_id") == "cheap-prov", (
        f"summary_provider_id 非空时应使用副模型 'cheap-prov'，"
        f"实际 call_kwargs={call_kwargs}"
    )
