"""Web API 处理逻辑（模块 F）。

设计要点：
- 本文件**严禁 import astrbot**，仅用标准库，保证 core/ 可离线单元测试。
- main.py 实现 `WebBridge` 鸭子类型接口（get_status / get_decisions / get_config_view /
  set_config_view / get_groups_view / set_groups_view / get_providers_view /
  get_interests_view / set_interests_view / get_tune_history_view /
  clear_tune_history_view / approve_tune / reject_tune / restore_tune /
  run_autotune_plan），并负责通过
  `context.register_web_api` 注册路由、把本模块返回的 `(status, json)` 封装为 HTTP 响应。
- `build_handlers(bridge)` 返回 17 个 async handler，签名统一为
  `async (params: dict, body: dict | None) -> tuple[int, dict]`。
- 统一响应格式：成功 `(200, {"ok": True, "data": ...})`；
  失败 `(400, {"ok": False, "error": "..."})`；内部异常 `(500, {"ok": False, "error": "..."})`。

参考 AstrBot `docs/zh/dev/star/guides/plugin-pages.md`：前端 Page 通过
`window.AstrBotPluginPage` bridge 调用，endpoint 为不含插件名前缀的相对路径
（如 `prosocial/status`），bridge 对普通 JSON 响应 resolve 为完整对象，非 2xx reject。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

# handler 类型别名：async (params, body) -> (http_status, json_body)
Handler = Callable[[dict, dict | None], Awaitable[tuple[int, dict]]]


class WebBridge:
    """main.py 实现此接口（鸭子类型），web.py 只依赖这些方法。

    同步方法：get_status / get_decisions / get_config_view / get_groups_view /
              get_providers_view / get_interests_view
    异步方法：set_config_view / set_groups_view / set_interests_view（返回 (ok, error)）/
              get_tune_history_view / clear_tune_history_view /
              approve_tune / reject_tune / restore_tune / run_autotune_plan（v0.3.10 T7）
    """

    def get_status(self) -> dict:  # pragma: no cover - 接口声明
        ...

    def get_decisions(self, limit: int) -> list[dict]:  # pragma: no cover
        ...

    def get_config_view(self) -> dict:  # pragma: no cover
        ...

    async def set_config_view(
        self, patch: dict
    ) -> tuple[bool, str]:  # pragma: no cover
        ...

    def get_groups_view(self) -> dict:  # pragma: no cover
        ...

    async def set_groups_view(
        self, patch: dict
    ) -> tuple[bool, str]:  # pragma: no cover
        ...

    def get_providers_view(self) -> dict:  # pragma: no cover
        ...

    def get_interests_view(self) -> dict:  # pragma: no cover
        ...

    async def set_interests_view(
        self, body: dict
    ) -> tuple[bool, str]:  # pragma: no cover
        ...

    def get_export_view(self) -> dict:  # pragma: no cover
        ...

    async def get_tune_history_view(
        self,
        limit: int = 50,
        offset: int = 0,
        *,
        status_filter: str | None = None,
        include_archived: bool = False,
        hide_days: int | None = None,
    ) -> dict:  # pragma: no cover
        """v0.3.6 F3：返回调参历史记录 + 统计摘要（v0.3.10 扩展过滤参数）。

        返回 ``{records: [...], stats: {total, analyze_count, apply_count, last_timestamp}}``。
        records 按 timestamp DESC 排序，每条含 id/timestamp/action/source/patch/
        keywords_patch/persona_revision/analysis/expected_effect/applied + 8 个新字段
        （original_values/pre_apply_values/applied_values/diagnosis/plan/status/
        approved_by/error_msg）。

        v0.3.10 新增关键字参数：
        - ``status_filter``：按 status 字段过滤（None 不过滤）
        - ``include_archived``：False 时隐藏 30 天前 non-pending 记录
        - ``hide_days``：归档隐藏阈值（None 时不做时间过滤，兼容旧调用方）
        """

    async def clear_tune_history_view(self) -> tuple[bool, str]:  # pragma: no cover
        """v0.3.6 F3：清空调参历史。返回 ``(ok, error)``。"""
        ...

    async def approve_tune(
        self, record_id: int, approved_by: str = "web"
    ) -> dict:  # pragma: no cover
        """v0.3.10：批准并 apply 一条 pending 记录。"""

    async def reject_tune(
        self, record_id: int, approved_by: str = "web"
    ) -> tuple[bool, str]:  # pragma: no cover
        """v0.3.10：拒绝一条 pending 记录。"""

    async def restore_tune(
        self, record_id: int
    ) -> tuple[bool, str]:  # pragma: no cover
        """v0.3.10：恢复一条 rejected 记录回 pending。"""

    async def run_autotune_plan(self, body: dict) -> dict:  # pragma: no cover
        """v0.3.10：两轮模式第二轮——基于 diagnosis 输出 plan。"""

    async def derive_wakeup_words_view(
        self, force: bool = True, top_n: int = 3
    ) -> dict:  # pragma: no cover
        """v0.3.14：手动触发从人设-兴趣交集推导强/弱触发词并写入 ConfigStore。

        Args:
            force: True 时无视用户已自定义，强制覆盖（按钮路径默认 True）
            top_n: 强触发词上限（默认 3）

        Returns:
            {strong: [...], weak: [...], high_keywords: [...],
             persona_text_len: int, applied: bool, error?: str}
        """

    async def run_autotune(self, body: dict) -> dict:  # pragma: no cover
        """LLM 诊断调参（v0.2.8 F3 引入；v0.2.9 T6.1 扩展透传字段）。

        body 字段：
        - action: ``"analyze"`` 分析最近决策数据生成建议；``"apply"`` 应用建议 patch
          （``body.patch`` 可选，缺省用 main 侧缓存的 ``_last_tune_suggestion``）
        - patch: apply 时可选 patch（缺省用 main 侧缓存建议）
        - style / guidance: analyze 风格偏好与用户补充指导（v0.2.8 F3）
        - force: bool，``True`` 跳过速率限制（v0.2.9 F4，仅 analyze 生效，仍 record 计入配额）
        - keywords_patch: apply 关键词增删（v0.2.9 F2，结构见 main._apply_keywords_patch）
        - persona_revision: apply 人设改写文本（v0.2.9 F2，合并入 persona_text 走重建路径）

        返回扁平 dict（透传给前端顶层字段）：
        ``{ok, analysis?, suggested_patch?, suggested_keywords_patch?, persona_revision?,
        expected_effect?, applied, updated?, regenerate?, keywords_updated?, rate_limit, error?}``

        - ``rate_limit``：v0.2.9 F4 状态块 ``{used, limit, next_available, cooldown_hours}``，
          无论 ok=True/False 都附带（前端展示「今日已用 N/M、下次可用时间」）
        - ok=False（如 LLM 解析失败、DENYLIST 校验失败、rate_limited）时仍由本方法返回，
          web 层透传给前端在 resolve 路径检查 ``.ok`` 与 ``.error``。
        """
        ...


def _ok(data: Any) -> tuple[int, dict]:
    """成功响应：200 + {"ok": True, "data": ...}"""
    return 200, {"ok": True, "data": data}


def _err(msg: str, status: int = 400) -> tuple[int, dict]:
    """失败响应：默认 400 + {"ok": False, "error": msg}"""
    return status, {"ok": False, "error": msg}


def build_handlers(bridge: WebBridge) -> dict[str, Handler]:
    """构造 17 个 Web API handler，key 形如 'GET /prosocial/status'。

    main.py 遍历此 dict，按 METHOD/PATH 注册到 `context.register_web_api`，
    并在自身 handler 中解析 query/body 调用对应函数，把返回的 (status, json) 转为响应。
    """

    async def get_status(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            return _ok(bridge.get_status())
        except Exception as e:  # 任何异常不致插件崩溃
            return _err(str(e), 500)

    async def get_decisions(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            raw = params.get("limit", 50)
            try:
                limit = int(raw)
            except (TypeError, ValueError):
                return _err("limit 必须是整数")
            # clamp 到 [1, 500]，避免极端值
            if limit < 1:
                limit = 1
            elif limit > 500:
                limit = 500
            return _ok(bridge.get_decisions(limit))
        except Exception as e:
            return _err(str(e), 500)

    async def post_dryrun(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            # BUG-3: 显式拒绝 None / 非 dict body（原 body = body or {} 把 None 静默转空 dict，
            # 随后 body.get("enabled") 缺失 → 返回 400，但 None 与 {} 行为不一致；统一前置拦截）
            if body is None:
                return _err("请求体不能为空")
            if not isinstance(body, dict):
                return _err("请求体必须是 JSON 对象")
            enabled = body.get("enabled")
            # 严格 bool 校验：不接受 "yes"/1 等隐式真值
            if not isinstance(enabled, bool):
                return _err("enabled 必须是布尔值")
            # 复用 config 写入通道（set_config_view 负责类型/范围校验与 save_config）
            ok, err = await bridge.set_config_view({"dry_run": enabled})
            if not ok:
                return _err(err)
            return _ok({"dry_run": enabled})
        except Exception as e:
            return _err(str(e), 500)

    async def get_config(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            return _ok(bridge.get_config_view())
        except Exception as e:
            return _err(str(e), 500)

    async def post_config(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            # BUG-3: 显式拒绝 None body（原 body = body or {} 把 None 静默转空 dict，
            # 空 patch 合法 → 200，与 dryrun 缺 enabled → 400 行为不一致；PRD §8.14 要求非法参数被拒）
            if body is None:
                return _err("请求体不能为空")
            if not isinstance(body, dict):
                return _err("请求体必须是 JSON 对象")
            ok, err = await bridge.set_config_view(body)
            if not ok:
                return _err(err)
            # 返回已更新键数（set_config_view 事务性：ok 则全量写入；特殊键由 set_many 拒绝）
            return _ok({"updated": len(body)})
        except Exception as e:
            return _err(str(e), 500)

    async def get_groups(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            return _ok(bridge.get_groups_view())
        except Exception as e:
            return _err(str(e), 500)

    async def post_groups(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            # BUG-3: 显式拒绝 None body（同 post_config，保持三个 POST handler 行为一致）
            if body is None:
                return _err("请求体不能为空")
            if not isinstance(body, dict):
                return _err("请求体必须是 JSON 对象")
            ok, err = await bridge.set_groups_view(body)
            if not ok:
                return _err(err)
            return _ok(bridge.get_groups_view())
        except Exception as e:
            return _err(str(e), 500)

    async def get_providers(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            return _ok(bridge.get_providers_view())
        except Exception as e:
            return _err(str(e), 500)

    async def get_interests(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            return _ok(bridge.get_interests_view())
        except Exception as e:
            return _err(str(e), 500)

    async def post_interests(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            # 显式拒绝 None / 非 dict body（与 post_config/post_groups 行为一致）
            if body is None:
                return _err("请求体不能为空")
            if not isinstance(body, dict):
                return _err("请求体必须是 JSON 对象")
            ok, err = await bridge.set_interests_view(body)
            if not ok:
                return _err(err)
            return _ok({"ok": True})
        except Exception as e:
            return _err(str(e), 500)

    async def get_export(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            return _ok(bridge.get_export_view())
        except Exception as e:
            return _err(str(e), 500)

    async def post_autotune(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            # 显式拒绝 None / 非 dict body（与 post_config/post_groups 行为一致）
            if body is None:
                return _err("请求体不能为空")
            if not isinstance(body, dict):
                return _err("请求体必须是 JSON 对象")
            # v0.2.9 T6.1：显式校验 force / keywords_patch / persona_revision 类型
            # （main.run_autotune 会再校验，web 层前置拦截非法类型便于排查，
            # 与 post_dryrun 严格校验 enabled 是 bool 同一原则）
            if "force" in body and not isinstance(body["force"], bool):
                return _err("force 必须是布尔值")
            if "keywords_patch" in body and body["keywords_patch"] is not None:
                if not isinstance(body["keywords_patch"], dict):
                    return _err("keywords_patch 必须是 JSON 对象")
            if "persona_revision" in body and body["persona_revision"] is not None:
                if not isinstance(body["persona_revision"], str):
                    return _err("persona_revision 必须是字符串")
            # run_autotune 返回扁平 dict {ok, analysis?, suggested_patch?,
            # suggested_keywords_patch?, persona_revision?, expected_effect?,
            # applied, updated?, regenerate?, keywords_updated?, rate_limit, error?}，
            # 透传为响应体顶层字段（前端 bridge.apiPost resolve 后直接读 resp.rate_limit
            # 等，非 _ok 包装）。ok=False（rate_limited/LLM 解析失败等业务错误）仍用 200，
            # 便于前端在 resolve 路径检查 .ok；协议错误（非 dict body/字段类型错）与
            # 异常走 400/500，bridge reject 由前端 catch 处理。
            result = await bridge.run_autotune(body)
            if not isinstance(result, dict):
                return _err("run_autotune 返回类型异常", 500)
            return 200, result
        except Exception as e:
            return _err(str(e), 500)

    async def get_tune_history(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            # 解析 limit/offset query 参数，缺省 limit=50 / offset=0
            raw_limit = params.get("limit", 50)
            raw_offset = params.get("offset", 0)
            try:
                limit = int(raw_limit)
            except (TypeError, ValueError):
                return _err("limit 必须是整数")
            try:
                offset = int(raw_offset)
            except (TypeError, ValueError):
                return _err("offset 必须是整数")
            # clamp 到合理范围
            if limit < 1:
                limit = 1
            elif limit > 500:
                limit = 500
            if offset < 0:
                offset = 0
            # v0.3.10：新增 query 参数 status / include_archived / hide_days
            # status 仅识别 pending / pending_diagnosis，其他值不过滤（避免注入任意字符串）
            status_filter = params.get("status") or None
            if status_filter not in ("pending", "pending_diagnosis", None):
                status_filter = None
            include_archived = str(params.get("include_archived", "0")).lower() in (
                "1",
                "true",
                "yes",
            )
            hide_days = None
            if "hide_days" in params:
                try:
                    hide_days = int(params["hide_days"])
                except (TypeError, ValueError):
                    pass
            data = await bridge.get_tune_history_view(
                limit=limit,
                offset=offset,
                status_filter=status_filter,
                include_archived=include_archived,
                hide_days=hide_days,
            )
            return _ok(data)
        except Exception as e:
            return _err(str(e), 500)

    async def delete_tune_history(params: dict, body: dict | None) -> tuple[int, dict]:
        try:
            ok, err = await bridge.clear_tune_history_view()
            if not ok:
                return _err(err)
            return _ok({"cleared": True})
        except Exception as e:
            return _err(str(e), 500)

    async def post_tune_history(params: dict, body: dict | None) -> tuple[int, dict]:
        """POST 调参历史操作（v0.3.10 扩展批准工作流）。

        action: ``clear`` 清空 / ``approve`` 批准并 apply / ``reject`` 拒绝 /
        ``restore`` 恢复回 pending / ``plan`` 两轮模式第二轮生成 plan。
        bridge 无 apiDelete，前端用 action=clear 清空历史。
        """
        try:
            if body is None:
                return _err("请求体不能为空")
            if not isinstance(body, dict):
                return _err("请求体必须是 JSON 对象")
            action = body.get("action", "")
            if action == "clear":
                ok, err = await bridge.clear_tune_history_view()
                if not ok:
                    return _err(err)
                return _ok({"cleared": True})

            # v0.3.10 T7：批准工作流 action（approve/reject/restore 共用 record_id 解析）
            if action in ("approve", "reject", "restore"):
                record_id = body.get("record_id")
                if record_id is None:
                    return _err("缺少 record_id")
                try:
                    record_id = int(record_id)
                except (TypeError, ValueError):
                    return _err("record_id 必须是整数")
                if action == "approve":
                    approved_by = str(body.get("approved_by", "web") or "web")
                    # approve_tune 返回 llm_autotune 响应 dict（含 ok 字段），透传给前端
                    result = await bridge.approve_tune(record_id, approved_by)
                    if not isinstance(result, dict):
                        return _err("approve_tune 返回类型异常", 500)
                    return 200, result
                if action == "reject":
                    approved_by = str(body.get("approved_by", "web") or "web")
                    ok, err = await bridge.reject_tune(record_id, approved_by)
                    if not ok:
                        return _err(err)
                    return _ok({"rejected": True, "record_id": record_id})
                # action == "restore"
                ok, err = await bridge.restore_tune(record_id)
                if not ok:
                    return _err(err)
                return _ok({"restored": True, "record_id": record_id})

            if action == "plan":
                # 两轮模式第二轮：body 含 record_id/style/guidance，透传给 run_autotune_plan
                result = await bridge.run_autotune_plan(body)
                if not isinstance(result, dict):
                    return _err("run_autotune_plan 返回类型异常", 500)
                return 200, result

            return _err("未知 action，支持: clear / approve / reject / restore / plan")
        except Exception as e:
            return _err(str(e), 500)

    async def post_autotune_plan(params: dict, body: dict | None) -> tuple[int, dict]:
        """v0.3.10 T7：两轮模式第二轮独立端点，body 含 record_id/style/guidance。"""
        try:
            if body is None:
                return _err("请求体不能为空")
            if not isinstance(body, dict):
                return _err("请求体必须是 JSON 对象")
            result = await bridge.run_autotune_plan(body)
            if not isinstance(result, dict):
                return _err("run_autotune_plan 返回类型异常", 500)
            return 200, result
        except Exception as e:
            return _err(str(e), 500)

    async def post_wakeup_words_derive(
        params: dict, body: dict | None
    ) -> tuple[int, dict]:
        """v0.3.14：POST /prosocial/wakeup_words/derive — 手动触发推导填充。"""
        try:
            if body is None:
                body = {}
            if not isinstance(body, dict):
                return _err("请求体必须是 JSON 对象")
            force = body.get("force", True)
            if not isinstance(force, bool):
                return _err("force 必须是布尔值")
            top_n_raw = body.get("top_n", 3)
            try:
                top_n = int(top_n_raw)
            except (TypeError, ValueError):
                return _err("top_n 必须是整数")
            if top_n < 1 or top_n > 20:
                return _err("top_n 必须在 1~20 之间")
            result = await bridge.derive_wakeup_words_view(force=force, top_n=top_n)
            if not isinstance(result, dict):
                return _err("derive_wakeup_words_view 返回类型异常", 500)
            return _ok(result)
        except Exception as e:
            return _err(str(e), 500)

    return {
        "GET /prosocial/status": get_status,
        "GET /prosocial/decisions": get_decisions,
        "POST /prosocial/dryrun": post_dryrun,
        "GET /prosocial/config": get_config,
        "POST /prosocial/config": post_config,
        "GET /prosocial/groups": get_groups,
        "POST /prosocial/groups": post_groups,
        "GET /prosocial/providers": get_providers,
        "GET /prosocial/interests": get_interests,
        "POST /prosocial/interests": post_interests,
        "GET /prosocial/export": get_export,
        "POST /prosocial/autotune": post_autotune,
        "POST /prosocial/autotune_plan": post_autotune_plan,
        "GET /prosocial/tune_history": get_tune_history,
        "DELETE /prosocial/tune_history": delete_tune_history,
        "POST /prosocial/tune_history": post_tune_history,
        "POST /prosocial/wakeup_words/derive": post_wakeup_words_derive,
    }
