"""Tests for AstrBot version compatibility and Dashboard views metadata.

Covers:
- ``metadata.yaml`` ``astrbot_version`` floor covers the ``views:`` key (4.29+).
- ``views`` metadata declares ``prosocial`` and the matching view directory entry exists.
- Default chat provider resolution uses async ``get_using_provider_async`` on 4.27.3+
  and sync ``get_using_provider`` on older Context, so ``llm_fn`` and
  ``summary_llm_fn`` never silently fall back to ``get_all_providers()[0]``.
"""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import yaml
from packaging.specifiers import SpecifierSet
from packaging.version import Version

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _make_context(async_getter=None, sync_getter=None):
    """Build a minimal Context stand-in with selectable provider getters."""
    ctx = types.SimpleNamespace(
        get_all_providers=MagicMock(
            return_value=[
                types.SimpleNamespace(
                    meta=lambda: types.SimpleNamespace(id="first-prov")
                )
            ]
        ),
        llm_generate=AsyncMock(
            return_value=types.SimpleNamespace(completion_text="generated")
        ),
    )
    if async_getter is not None:
        ctx.get_using_provider_async = async_getter
    if sync_getter is not None:
        ctx.get_using_provider = sync_getter
    return ctx


def _provider(provider_id: str):
    return types.SimpleNamespace(meta=lambda: types.SimpleNamespace(id=provider_id))


def _bare_plugin(context, config=None):
    """Construct a CallbacksMixin-equipped bare plugin without main.py imports."""
    from core.plugin.callbacks import CallbacksMixin

    class _Plugin(CallbacksMixin):
        pass

    plugin = _Plugin()
    plugin._log = MagicMock()
    plugin.config = config if config is not None else {}
    plugin.context = context
    return plugin


def test_metadata_views_and_version_floor():
    """views metadata matches views/ entry and requires AstrBot 4.29+."""
    metadata = yaml.safe_load((_ROOT / "metadata.yaml").read_text(encoding="utf-8"))
    spec = SpecifierSet(metadata["astrbot_version"])
    assert Version("4.29.0") in spec, (
        f"views: key requires AstrBot 4.29+, got {metadata['astrbot_version']!r}"
    )
    assert Version("4.28.2") not in spec, (
        f"4.28.x ignores views:, should be excluded, got {metadata['astrbot_version']!r}"
    )
    assert Version("4.30.5") in spec, (
        f"host AstrBot 4.30.5 must be supported, got {metadata['astrbot_version']!r}"
    )

    views = metadata.get("views")
    assert isinstance(views, list) and views, "metadata.yaml must declare views"
    names = [view["name"] if isinstance(view, dict) else view for view in views]
    assert "prosocial" in names, f"expected views entry 'prosocial', got {names}"
    entry = next(
        v for v in views if (v["name"] if isinstance(v, dict) else v) == "prosocial"
    )
    assert isinstance(entry, dict) and entry.get("title"), (
        "views entry must provide a title so Dashboard does not fall back to 'prosocial'"
    )
    # AstrBot 4.29+ accepts "views" (preferred) or "pages" as the plugin view root.
    entries = [
        root / "prosocial" / "index.html"
        for root in (_ROOT / "views", _ROOT / "pages")
        if (root / "prosocial" / "index.html").is_file()
    ]
    assert entries, "views entry HTML missing under views/prosocial or pages/prosocial"


def test_llm_fn_uses_async_default_provider():
    """llm_fn uses 4.27.3+ async getter rather than get_all_providers()[0]."""
    ctx = _make_context(
        async_getter=AsyncMock(return_value=_provider("default-prov")),
        sync_getter=MagicMock(return_value=_provider("wrong-prov")),
    )
    plugin = _bare_plugin(ctx)

    result = asyncio.run(plugin._make_llm_fn()("hello"))

    assert result == "generated"
    ctx.get_using_provider_async.assert_awaited_once_with(None)
    ctx.get_using_provider.assert_not_called()
    assert ctx.llm_generate.await_args.kwargs["chat_provider_id"] == "default-prov"


def test_llm_fn_uses_sync_default_provider_on_legacy_context():
    """4.16–4.27.2 Context has no async getter; sync getter resolves the default."""
    ctx = _make_context(sync_getter=MagicMock(return_value=_provider("legacy-default")))
    assert not hasattr(ctx, "get_using_provider_async")
    plugin = _bare_plugin(ctx)

    result = asyncio.run(plugin._make_llm_fn()("hello"))

    assert result == "generated"
    ctx.get_using_provider.assert_called_once_with(None)
    assert ctx.llm_generate.await_args.kwargs["chat_provider_id"] == "legacy-default"


def test_summary_llm_fn_uses_async_and_sync_default_provider():
    """summary_llm_fn resolves the configured default on both API generations."""
    async_ctx = _make_context(
        async_getter=AsyncMock(return_value=_provider("async-default"))
    )
    assert asyncio.run(_bare_plugin(async_ctx)._make_summary_llm_fn()("summarize")) == (
        "generated"
    )
    async_ctx.get_using_provider_async.assert_awaited_once_with(None)
    assert async_ctx.llm_generate.await_args.kwargs["chat_provider_id"] == (
        "async-default"
    )

    sync_ctx = _make_context(
        sync_getter=MagicMock(return_value=_provider("sync-default"))
    )
    assert asyncio.run(_bare_plugin(sync_ctx)._make_summary_llm_fn()("summarize")) == (
        "generated"
    )
    sync_ctx.get_using_provider.assert_called_once_with(None)
    assert sync_ctx.llm_generate.await_args.kwargs["chat_provider_id"] == "sync-default"


def test_llm_fn_logs_when_both_provider_getters_fail():
    """Provider resolution failure is logged instead of silently swallowed."""
    ctx = _make_context(
        async_getter=AsyncMock(side_effect=RuntimeError("async boom")),
        sync_getter=MagicMock(side_effect=RuntimeError("sync boom")),
    )
    plugin = _bare_plugin(ctx)

    asyncio.run(plugin._make_llm_fn()("hello"))

    assert plugin._log.call_count >= 1
    assert any("provider" in str(call).lower() for call in plugin._log.call_args_list)
    messages = [str(call.args[1]) for call in plugin._log.call_args_list]
    assert not any(msg.count("[ProSocial]") > 1 for msg in messages), messages


def test_llm_fn_sync_fallback_returning_none_does_not_claim_success():
    """A sync fallback that returns None must not log a success message."""
    ctx = _make_context(
        async_getter=AsyncMock(side_effect=RuntimeError("async boom")),
        sync_getter=MagicMock(return_value=None),
    )
    plugin = _bare_plugin(ctx)

    asyncio.run(plugin._make_llm_fn()("hello"))

    messages = [str(call.args[1]) for call in plugin._log.call_args_list]
    assert any("sync returned no provider" in msg for msg in messages), messages
    assert not any("fallback succeeded" in msg for msg in messages), messages


def test_llm_fn_async_none_only_when_no_providers_configured():
    """Async None means no providers exist; skip generation without wrong-model fallback."""
    ctx = _make_context(
        async_getter=AsyncMock(return_value=None),
        sync_getter=MagicMock(return_value=_provider("wrong-prov")),
    )
    ctx.get_all_providers = MagicMock(return_value=[])
    plugin = _bare_plugin(ctx)

    result = asyncio.run(plugin._make_llm_fn()("hello"))

    assert result == ""
    ctx.get_using_provider_async.assert_awaited_once_with(None)
    ctx.get_using_provider.assert_not_called()
    ctx.get_all_providers.assert_called_once_with()
    ctx.llm_generate.assert_not_awaited()
    assert any(
        "无可用 chat provider" in str(call.args[1])
        for call in plugin._log.call_args_list
    )
    assert not any(
        "default chat provider resolution failed" in str(call.args[1])
        for call in plugin._log.call_args_list
    )
