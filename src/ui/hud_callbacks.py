"""HUD コールバック関数群を管理するクラス"""

from __future__ import annotations

from copy import deepcopy
from src import dialogue_service
import time
from typing import TYPE_CHECKING, Any, Callable

from src.action_proposal.advisory_provider import get_advisory_display_items
from src.operation_reader import format_operation_summary, get_active_operation
from src.actor_view_state import (
    inject_actor_discovery,
    set_actor_location,
    sync_actor_view_to_legacy,
)
from src.perceived_world import build_perceived_world, format_perceived_world_summary
from src.rc_ai import RC_ADVISORY_SCHEMA_VERSION, generate_rc_advisory
from src.rc_belief import get_subjective_history, project_pending_rc_beliefs
from src.rc_context import build_rc_context_bundle
from src.rc_memory import get_actor_memory_sources, project_pending_rc_memories
from src.utility.config_loader import is_hud_debug_enabled, is_hud_demo_enabled

if TYPE_CHECKING:
    from src.game_context import GameContext


RC_INTENT_LABELS = {
    "advance_inquiry_first_testimony": "最初の証言を固める",
    "avoid_unsafe_escape_route": "危険な逃走経路を避ける",
}

RC_INTENT_REASONS = {
    "advance_inquiry_first_testimony": (
        "進行中の聞き込みOperationのMiniGoalに対応している"
    ),
}

RC_ADVISORY_EXECUTION_FIELDS = (
    "schema_version",
    "actor_id",
    "selected_intent",
    "preferred_action_id",
    "preferred_action_layer",
    "preferred_params",
)
RC_ADVISORY_EXECUTABLE_ACTION_IDS = frozenset({"choose_first_inquiry_target"})


def _build_rc_advisory_execution_snapshot(
    advisory: dict | None,
) -> dict[str, Any] | None:
    """Return the non-persistent fields used to revalidate manual adoption."""

    if not isinstance(advisory, dict):
        return None
    if advisory.get("schema_version") != RC_ADVISORY_SCHEMA_VERSION:
        return None
    actor_id = advisory.get("actor_id")
    selected_intent = advisory.get("selected_intent")
    action_id = advisory.get("preferred_action_id")
    layer = advisory.get("preferred_action_layer")
    params = advisory.get("preferred_params")
    if not isinstance(actor_id, str) or not actor_id:
        return None
    if not isinstance(selected_intent, str) or not selected_intent:
        return None
    if selected_intent == "no_safe_action":
        return None
    if not isinstance(action_id, str) or not action_id:
        return None
    if not isinstance(layer, str) or not layer:
        return None
    if not isinstance(params, dict):
        return None
    return {
        field: deepcopy(advisory.get(field))
        for field in RC_ADVISORY_EXECUTION_FIELDS
    }


def _is_supported_rc_advisory_execution(
    snapshot: dict[str, Any] | None,
    actor_id: str | None,
) -> bool:
    if not isinstance(snapshot, dict) or snapshot.get("actor_id") != actor_id:
        return False
    if snapshot.get("preferred_action_id") not in RC_ADVISORY_EXECUTABLE_ACTION_IDS:
        return False
    if snapshot.get("preferred_action_layer") != "HUD":
        return False
    return snapshot.get("preferred_params") == {}


def _build_rc_advisory_display_item(
    advisory: dict | None,
    bundle: dict | None,
    *,
    get_action_spec: Callable[[str], Any],
) -> dict[str, Any] | None:
    """Adapt one RC advisory into HUD-only display data."""
    if not isinstance(advisory, dict) or not isinstance(bundle, dict):
        return None

    selected_intent = advisory.get("selected_intent")
    preferred_action_id = advisory.get("preferred_action_id")
    if selected_intent == "no_safe_action":
        return None
    if not isinstance(selected_intent, str) or not selected_intent:
        return None
    if not isinstance(preferred_action_id, str) or not preferred_action_id:
        return None

    actor_id = advisory.get("actor_id") or bundle.get("actor_id")
    if not isinstance(actor_id, str) or not actor_id:
        return None
    actor_profile = bundle.get("actor_profile")
    actor_label = (
        actor_profile.get("label")
        if isinstance(actor_profile, dict)
        else None
    )
    if not isinstance(actor_label, str) or not actor_label:
        actor_label = actor_id

    intent_label = RC_INTENT_LABELS.get(selected_intent)
    if not intent_label:
        interpretation = advisory.get("interpretation")
        intent_label = (
            interpretation
            if isinstance(interpretation, str) and interpretation
            else None
        )
    if not intent_label:
        return None

    action_label = None
    spec = get_action_spec(preferred_action_id)
    spec_label = getattr(spec, "label", None)
    if isinstance(spec_label, str) and spec_label:
        action_label = spec_label
    if not action_label:
        available_actions = bundle.get("available_actions")
        hud_actions = (
            available_actions.get("hud")
            if isinstance(available_actions, dict)
            else None
        )
        if isinstance(hud_actions, list):
            for action in hud_actions:
                if not isinstance(action, dict):
                    continue
                if action.get("action_id") != preferred_action_id:
                    continue
                candidate_label = action.get("label")
                if isinstance(candidate_label, str) and candidate_label:
                    action_label = candidate_label
                break
    if not action_label:
        return None

    reason = RC_INTENT_REASONS.get(selected_intent)
    if not reason:
        rationale = advisory.get("rationale")
        reason = rationale if isinstance(rationale, str) else ""

    return {
        "actor_id": actor_id,
        "actor_label": actor_label,
        "intent_label": intent_label,
        "action_label": action_label,
        "reason": reason,
        "debug": {
            "selected_intent": selected_intent,
            "preferred_action_id": preferred_action_id,
            "preferred_action_layer": advisory.get("preferred_action_layer"),
            "preferred_params": advisory.get("preferred_params"),
            "confidence": advisory.get("confidence"),
            "auto_execute": advisory.get("auto_execute"),
        },
    }


class HUDCallbacks:
    """
    DirectorHUD のコールバック関数を一元管理するクラス。

    simulation.py から HUD 関連のロジックを分離し、
    コードの見通しを良くする。
    """

    def __init__(
        self,
        ctx: GameContext,
        *,
        get_action_spec: Callable[[str], Any],
        pick_action: Callable,
        dispatch_action: Callable,
        ui_show_micro: Callable,
        director_clock_string: Callable[[dict | None], str],
        save_director_world: Callable[[dict], None],
        load_director_world: Callable[[dict | None], dict | None],
        ensure_clock: Callable[[dict], None],
        request_auto_step: Callable[[], None],
    ) -> None:
        self.ctx = ctx
        self._get_action_spec = get_action_spec
        self._pick_action = pick_action
        self._dispatch_action = dispatch_action
        self._ui_show_micro = ui_show_micro
        self._director_clock_string = director_clock_string
        self._save_director_world = save_director_world
        self._load_director_world = load_director_world
        self._ensure_clock = ensure_clock
        self._request_auto_step = request_auto_step
        self._rc_advisory_cache_actor_id: str | None = None
        self._rc_advisory_display: dict[str, Any] | None = None
        self._rc_advisory_snapshot: dict[str, Any] | None = None
        self._rc_affect_rgb: dict[str, Any] | None = None
        self._rc_advisory_execution_in_progress = False

    def _active_actor_mode(self) -> tuple[str | None, str]:
        ctx = self.ctx
        actor_obj = ctx.game_state.get("active_char")
        actor_id = actor_obj.name if actor_obj and hasattr(actor_obj, "name") else None
        get_actor_mode = getattr(ctx.director, "get_actor_mode", None)
        if callable(get_actor_mode):
            mode = get_actor_mode(
                ctx.director_world,
                actor_id,
                fallback_mode=ctx.director.mode,
            )
        else:
            mode = ctx.director.mode
        return actor_id, mode

    def _active_actor_micro_goal(self, *, reroll: bool = False) -> tuple[str | None, str]:
        actor_id, _mode = self._active_actor_mode()
        get_for_actor = getattr(self.ctx.director, "get_micro_goal_for_actor", None)
        if callable(get_for_actor):
            micro = get_for_actor(self.ctx.director_world, actor_id, reroll=reroll)
        else:
            get_micro = getattr(self.ctx.director, "get_micro_goal", None)
            micro = (
                get_micro(self.ctx.director_world, reroll=reroll)
                if callable(get_micro)
                else self.ctx.game_state.get("director_micro_goal")
            )
        return actor_id, micro

    def _show_active_micro_goal(
        self,
        *,
        reroll: bool = False,
        available_action_ids: set[str] | None = None,
    ) -> tuple[str | None, str]:
        actor_id, micro = self._active_actor_micro_goal(reroll=reroll)
        if available_action_ids is None:
            cached_actor_id = self.ctx.game_state.get("hud_cached_actor_id")
            cached_mode = self.ctx.game_state.get("hud_cached_action_mode")
            _current_actor_id, current_mode = self._active_actor_mode()
            if cached_actor_id == actor_id and cached_mode == current_mode:
                cached_actions = self.ctx.game_state.get("hud_cached_actions") or []
                available_action_ids = {action_id for action_id, _, _ in cached_actions}
            else:
                available_action_ids = set()

        get_action_id = getattr(
            self.ctx.director,
            "get_micro_goal_action_id_for_actor",
            None,
        )
        if callable(get_action_id):
            action_id = get_action_id(self.ctx.director_world, actor_id)
            display_micro = micro if action_id in available_action_ids else "未設定"
        else:
            # Compatibility for lightweight/legacy Director implementations.
            display_micro = micro
        self._ui_show_micro(display_micro, self.ctx.game_state, actor_id)
        return actor_id, display_micro

    @dialogue_service.serialized
    def refresh_hud(self) -> None:
        """HUD の表示を更新する"""
        ctx = self.ctx
        if ctx.director_hud is None:
            return
        if ctx.director_world is None:
            ctx.director_hud.set_progress(None)
            set_operation_summary = getattr(ctx.director_hud, "set_operation_summary", None)
            if callable(set_operation_summary):
                set_operation_summary(None)
            set_perceived_world_summary = getattr(
                ctx.director_hud,
                "set_perceived_world_summary",
                None,
            )
            if callable(set_perceived_world_summary):
                set_perceived_world_summary(None)
            ctx.director_hud.set_recommended(None, enabled=False)
            ctx.director_hud.set_actions([])
            ctx.director_hud.set_advisory_items([])
            self._rc_advisory_cache_actor_id = None
            self._rc_advisory_display = None
            self._rc_advisory_snapshot = None
            self._rc_affect_rgb = None
            self._set_rc_advisory_safely(None)
            self._set_rc_advisory_execution_state_safely(False, None)
            self._set_affect_safely(None)
            set_actor_mode = getattr(ctx.director_hud, "set_actor_mode", None)
            if callable(set_actor_mode):
                set_actor_mode(None, "")
            ctx.game_state["hud_cached_progress"] = None
            ctx.game_state["hud_cached_actions"] = []
            ctx.game_state["hud_cached_action_params"] = []
            ctx.game_state["hud_cached_actor_id"] = None
            ctx.game_state["hud_cached_action_mode"] = None
            ctx.game_state["hud_cached_recommended"] = {
                "label": None,
                "enabled": False,
                "action_id": None,
                "minutes": None,
            }
            ctx.game_state["hud_last_rendered_rev"] = ctx.game_state.get("hud_cache_rev", 0)
            return

        actor_id, action_mode = self._active_actor_mode()
        sync_actor_view_to_legacy(ctx.director_world, ctx.game_state, actor_id)
        set_operation_summary = getattr(ctx.director_hud, "set_operation_summary", None)
        if callable(set_operation_summary):
            operation = get_active_operation(ctx.director_world, actor_id)
            set_operation_summary(format_operation_summary(operation, actor_id))
        set_perceived_world_summary = getattr(
            ctx.director_hud,
            "set_perceived_world_summary",
            None,
        )
        if callable(set_perceived_world_summary):
            if getattr(ctx.director_hud, "show_debug_controls", is_hud_debug_enabled()):
                perceived_world = build_perceived_world(actor_id, ctx.director_world)
                set_perceived_world_summary(
                    format_perceived_world_summary(perceived_world)
                )
            else:
                set_perceived_world_summary(None)
        set_actor_modes = getattr(ctx.director_hud, "set_actor_modes", None)
        available_actor_modes = getattr(ctx.director, "available_actor_modes", None)
        if callable(set_actor_modes) and callable(available_actor_modes):
            set_actor_modes(
                available_actor_modes(actor_id),
                on_change=self.on_actor_mode_dropdown,
            )
        set_actor_mode = getattr(ctx.director_hud, "set_actor_mode", None)
        if callable(set_actor_mode):
            set_actor_mode(actor_id, action_mode)

        cache_rev = ctx.game_state.get("hud_cache_rev", 0)
        last_rendered_rev = ctx.game_state.get("hud_last_rendered_rev", -1)
        cached_actor_id = ctx.game_state.get("hud_cached_actor_id")
        cached_action_mode = ctx.game_state.get("hud_cached_action_mode")
        needs_recompute = (
            cache_rev != last_rendered_rev
            or cached_actor_id != actor_id
            or cached_action_mode != action_mode
            or self._rc_advisory_cache_actor_id != actor_id
        )
        if needs_recompute:
            if is_hud_debug_enabled():
                print(f"[HUD_DEBUG] recompute rev={cache_rev} last={last_rendered_rev}")
            progress_text = ctx.director.progress_text(ctx.director_world)
            ctx.game_state["hud_cached_progress"] = progress_text

            rec_action, rec_minutes, rec_label = ctx.director.recommended_action(ctx.director_world)
            if is_hud_debug_enabled():
                print(f"[HUD_DEBUG] rec_action={rec_action} minutes={rec_minutes} label={rec_label}")
            if isinstance(ctx.director_world, dict):
                if rec_action:
                    ctx.director_world["_recommended_action_id"] = rec_action
                else:
                    ctx.director_world.pop("_recommended_action_id", None)
            if rec_action:
                label = f"★ {rec_label or rec_action} (+{rec_minutes}m)"
                recommended = {
                    "label": label,
                    "enabled": True,
                    "action_id": rec_action,
                    "minutes": rec_minutes,
                }
            else:
                recommended = {
                    "label": "(Recommended)",
                    "enabled": False,
                    "action_id": None,
                    "minutes": None,
                }
            ctx.game_state["hud_cached_recommended"] = recommended

            list_for_actor = getattr(ctx.director, "list_actions_for_actor", None)
            if callable(list_for_actor):
                try:
                    action_records = list_for_actor(
                        actor_id,
                        action_mode,
                        world=ctx.director_world,
                        game_state=ctx.game_state,
                    )
                except TypeError:
                    action_records = list_for_actor(actor_id, action_mode)
            else:
                action_records = ctx.director.list_actions_for_mode(action_mode)
            mode_action_ids = {
                record.get("action") or record.get("id") or record.get("action_id")
                for record in action_records
                if isinstance(record, dict)
            }

            ctx.current_actions.clear()
            for record in action_records:
                action_id = None
                label = None
                minutes = None
                if isinstance(record, dict):
                    action_id = record.get("action") or record.get("id") or record.get("action_id")
                    label = record.get("text") or record.get("label")
                    raw_time = record.get("time_min")
                    if raw_time is not None:
                        try:
                            minutes = int(raw_time)
                        except (TypeError, ValueError):
                            pass
                if not action_id:
                    continue
                spec = self._get_action_spec(action_id)
                if not label:
                    label = spec.label if spec else action_id
                # time_min: record優先 → spec優先 → Noneのまま（ActionPipelineで再取得）
                if minutes is None and spec and spec.time_min:
                    minutes = spec.time_min
                ctx.current_actions.append((action_id, label, minutes))
            ctx.current_actions.sort(key=lambda item: item[0])

            # Affordance: evaluate opportunities and merge with director actions
            from src.affordance_bridge import (
                evaluate_opportunities, merge_with_director_actions, apply_label_overrides,
            )
            aff_rules = ctx.director.affordance_rules()
            opp_rules = aff_rules.get("opportunity_rules", [])
            governed: set[str] = set()
            if opp_rules:
                opportunities = evaluate_opportunities(
                    ctx.director_world, ctx.game_state,
                    opp_rules, mode=action_mode,
                )
                opportunities = [
                    opportunity
                    for opportunity in opportunities
                    if opportunity.get("action_id") in mode_action_ids
                ]
                governed = {r["action_id"] for r in opp_rules if r.get("action_id")}
                if is_hud_debug_enabled():
                    aff_state = ctx.director_world.get("affordances", {})
                    print(f"[HUD_DEBUG] discoveries={aff_state.get('discoveries', [])}")
                    print(f"[HUD_DEBUG] spent_opp={aff_state.get('spent_opportunities', set())}")
                    print(f"[HUD_DEBUG] director_raw={[a[0] for a in ctx.current_actions]}")
                    print(f"[HUD_DEBUG] visible_opps={[o['action_id'] for o in opportunities]}")
                    print(f"[HUD_DEBUG] governed={sorted(governed)}")
                ctx.current_actions[:] = merge_with_director_actions(
                    ctx.current_actions, opportunities, governed,
                )

            # Affordance: contextual label overrides
            label_rules = aff_rules.get("label_rules", [])
            if label_rules:
                ctx.current_actions[:] = apply_label_overrides(
                    ctx.current_actions, ctx.game_state,
                    label_rules, mode=action_mode,
                )


            # Suppress recommended action if governed and not currently visible
            if rec_action and rec_action in governed:
                visible_ids = {aid for aid, _, _ in ctx.current_actions}
                if rec_action not in visible_ids:
                    recommended = {
                        "label": "(Recommended)",
                        "enabled": False,
                        "action_id": None,
                        "minutes": None,
                    }
                    ctx.game_state["hud_cached_recommended"] = recommended
                    if is_hud_debug_enabled():
                        print(f"[HUD_DEBUG] recommended {rec_action} suppressed (governed)")

            if is_hud_debug_enabled():
                print("[HUD_DEBUG] actions=", [aid for (aid, _, _) in ctx.current_actions])
            ctx.game_state["hud_cached_actions"] = ctx.current_actions.copy()
            ctx.game_state["hud_cached_action_params"] = [None for _ in ctx.current_actions]
            ctx.game_state["hud_cached_actor_id"] = actor_id
            ctx.game_state["hud_cached_action_mode"] = action_mode
            self._recompute_rc_advisory(actor_id)
            ctx.game_state["hud_last_rendered_rev"] = cache_rev

        ctx.director_hud.set_progress(ctx.game_state.get("hud_cached_progress"))
        recommended = ctx.game_state.get("hud_cached_recommended") or {}
        ctx.director_hud.set_recommended(
            recommended.get("label"),
            enabled=bool(recommended.get("enabled")),
        )
        cached_actions = ctx.game_state.get("hud_cached_actions") or []
        ctx.current_actions[:] = list(cached_actions)
        ctx.director_hud.set_actions(list(cached_actions))
        self._show_active_micro_goal(
            available_action_ids={action_id for action_id, _, _ in cached_actions},
        )
        self._apply_cached_rc_advisory(actor_id)
        self._apply_cached_rc_advisory_execution_state(actor_id)
        self._apply_cached_affect(actor_id)
        self._refresh_advisory_items()

        # RO 助言表示
        ro_rec = ctx.game_state.get("ro_recommendation")
        if ro_rec and isinstance(ro_rec, dict):
            action_id = ro_rec.get("action_id", "")
            why = ro_rec.get("why", "")
            ro_text = f"[{action_id}] {why}" if action_id else ""
            ctx.director_hud.set_ro_recommendation(ro_text)
        else:
            ctx.director_hud.set_ro_recommendation(None)

        # Location 表示
        loc = ctx.game_state.get("current_location", "")
        ctx.director_hud.set_location(loc)
        if getattr(ctx.director_hud, "show_debug_controls", is_hud_debug_enabled()):
            set_discovery_options = getattr(ctx.director_hud, "set_discovery_options", None)
            if callable(set_discovery_options):
                set_discovery_options(self._get_injectable_discoveries(actor_id))

    def _refresh_advisory_items(self) -> None:
        hud = self.ctx.director_hud
        if hud is None:
            return
        actor_obj = self.ctx.game_state.get("active_char")
        actor_id = actor_obj.name if actor_obj and hasattr(actor_obj, "name") else None
        try:
            items = get_advisory_display_items(actor_id=actor_id, limit=3)
        except Exception as exc:
            if is_hud_debug_enabled():
                print(f"[HUD_DEBUG] advisory provider failed: {exc}")
            items = []
        hud.set_advisory_items(items)

    def _recompute_rc_advisory(self, actor_id: str | None) -> None:
        self._rc_advisory_cache_actor_id = actor_id
        self._rc_advisory_display = None
        self._rc_advisory_snapshot = None
        self._rc_affect_rgb = None
        if not actor_id:
            return
        try:
            bundle = build_rc_context_bundle(
                actor_id,
                self.ctx.game_state,
                self.ctx.director,
            )
        except Exception as exc:
            if is_hud_debug_enabled():
                print(f"[HUD_DEBUG] RC context bundle failed: {exc}")
            return

        emotion = bundle.get("emotion") if isinstance(bundle, dict) else None
        if isinstance(emotion, dict):
            self._rc_affect_rgb = dict(emotion)

        try:
            advisory = generate_rc_advisory(bundle)
            self._rc_advisory_snapshot = _build_rc_advisory_execution_snapshot(
                advisory
            )
            self._rc_advisory_display = _build_rc_advisory_display_item(
                advisory,
                bundle,
                get_action_spec=self._get_action_spec,
            )
        except Exception as exc:
            if is_hud_debug_enabled():
                print(f"[HUD_DEBUG] RC advisory failed: {exc}")

    def _apply_cached_rc_advisory(self, actor_id: str | None) -> None:
        display_item = (
            self._rc_advisory_display
            if self._rc_advisory_cache_actor_id == actor_id
            else None
        )
        self._set_rc_advisory_safely(display_item)

    def _rc_advisory_execution_available(
        self,
        actor_id: str | None,
        *,
        ignore_busy: bool = False,
    ) -> bool:
        return (
            self._rc_advisory_cache_actor_id == actor_id
            and self._rc_advisory_display is not None
            and _is_supported_rc_advisory_execution(
                self._rc_advisory_snapshot,
                actor_id,
            )
            and (ignore_busy or not self._rc_advisory_execution_in_progress)
        )

    def _apply_cached_rc_advisory_execution_state(
        self,
        actor_id: str | None,
    ) -> None:
        if self._rc_advisory_execution_in_progress:
            self._set_rc_advisory_execution_state_safely(False, "再検証中…")
            return
        self._set_rc_advisory_execution_state_safely(
            self._rc_advisory_execution_available(actor_id),
            None,
        )

    def _apply_cached_affect(self, actor_id: str | None) -> None:
        emotion = (
            self._rc_affect_rgb
            if self._rc_advisory_cache_actor_id == actor_id
            else None
        )
        self._set_affect_safely(emotion)

    def _set_rc_advisory_safely(self, display_item: dict[str, Any] | None) -> None:
        hud = self.ctx.director_hud
        setter = getattr(hud, "set_rc_advisory", None)
        if not callable(setter):
            return
        try:
            setter(display_item)
        except Exception as exc:
            if is_hud_debug_enabled():
                print(f"[HUD_DEBUG] RC advisory HUD setter failed: {exc}")

    def _set_rc_advisory_execution_state_safely(
        self,
        enabled: bool,
        status: str | None,
    ) -> None:
        hud = self.ctx.director_hud
        setter = getattr(hud, "set_rc_advisory_execution_state", None)
        if not callable(setter):
            return
        try:
            setter(enabled, status)
        except Exception as exc:
            if is_hud_debug_enabled():
                print(f"[HUD_DEBUG] RC advisory execution HUD setter failed: {exc}")

    def _set_affect_safely(self, emotion: dict[str, Any] | None) -> None:
        hud = self.ctx.director_hud
        setter = getattr(hud, "set_affect", None)
        if not callable(setter):
            return
        try:
            setter(emotion)
        except Exception as exc:
            if is_hud_debug_enabled():
                print(f"[HUD_DEBUG] AFFECT HUD setter failed: {exc}")

    def hud_adjust_value(self, path: list, delta: float, *, minimum=None, maximum=None) -> None:
        """HUD から値を調整する"""
        node = self.ctx.director_world
        if node is None:
            return
        for key in path[:-1]:
            if not isinstance(node, dict):
                return
            node = node.get(key)
        if not isinstance(node, dict):
            return
        leaf_key = path[-1]
        value = node.get(leaf_key, 0)
        if not isinstance(value, (int, float)):
            return
        new_value = value + delta
        if minimum is not None:
            new_value = max(minimum, new_value)
        if maximum is not None:
            new_value = min(maximum, new_value)
        node[leaf_key] = new_value

    def on_show_micro(self) -> None:
        """マイクロゴールを表示する"""
        ctx = self.ctx
        if ctx.director_world is None:
            return
        actor_id, micro = self._show_active_micro_goal(reroll=False)
        micro_text = micro or "(MicroGoal なし)"
        print(f"[UI] MicroGoal({actor_id or 'Director'}): {micro_text}")

    def on_reroll(self) -> None:
        """マイクロゴールを再抽選する"""
        ctx = self.ctx
        if ctx.director_world is None:
            return
        actor_id, micro = self._show_active_micro_goal(reroll=True)
        micro_text = micro or "(MicroGoal なし)"
        print(f"[UI] MicroGoal({actor_id or 'Director'}, reroll): {micro_text}")
        self.refresh_hud()

    @dialogue_service.serialized
    def ai_step_once(self) -> None:
        """AI による1ステップ実行"""
        ctx = self.ctx
        if dialogue_service.active(ctx.game_state):
            return
        if ctx.director_world is None:
            return

        actor_id, _actor_mode = self._active_actor_mode()
        actions = ctx.director.list_actions_for_mode(ctx.director.mode) or []
        _micro_actor_id, micro = self._active_actor_micro_goal(reroll=False)
        action_id, tmin, reason = self._pick_action(ctx.director_world, ctx.director.mode, actions, micro)

        if not action_id:
            clear_for_actor = getattr(ctx.director, "clear_micro_goal_for_actor", None)
            if callable(clear_for_actor):
                clear_for_actor(ctx.director_world, actor_id)
            else:
                ctx.director.clear_micro_goal()
            self.on_show_micro()
            self.refresh_hud()
            print("[RC_AI] no action; rerolled micro")
            return

        # actor別emotionを参照（なければworld.emotionにfallback）
        actor_obj = ctx.game_state.get("active_char")
        actor_id = actor_obj.name if actor_obj and hasattr(actor_obj, "name") else None
        emotions_by_actor = ctx.game_state.get("emotions_by_actor", {})
        if actor_id and actor_id in emotions_by_actor:
            emo_before = emotions_by_actor[actor_id].copy()
        else:
            emo_before = ctx.director_world.get("emotion", {}).copy()

        self._dispatch_action(
            action_id,
            actor_obj=actor_obj,
            args=[],
            time_min_override=tmin,
            source="RC_AI",
        )
        ctx.game_state["last_auto_ts"] = time.monotonic()
        if isinstance(ctx.director_world, dict):
            ctx.director_world["_last_action_id"] = action_id

        # actor別emotionを参照（なければworld.emotionにfallback）
        if actor_id and actor_id in emotions_by_actor:
            emo_after = emotions_by_actor[actor_id].copy()
        else:
            emo_after = ctx.director_world.get("emotion", {})
        print(
            f"[RC_AI] actor={actor_id} picked={action_id} reason={reason} "
            f"emotion R:{emo_before.get('R')}→{emo_after.get('R')} "
            f"G:{emo_before.get('G')}→{emo_after.get('G')} "
            f"B:{emo_before.get('B')}→{emo_after.get('B')}"
        )
        clock_label = self._director_clock_string(ctx.director_world)
        if ctx.director_hud is not None:
            ctx.director_hud.set_clock(clock_label)
        non_progress_actions = {"switch_character", "感情を設定する"}
        is_done_for_actor = getattr(ctx.director, "is_micro_goal_done_for_actor", None)
        actor_micro_done = (
            is_done_for_actor(ctx.director_world, actor_id)
            if callable(is_done_for_actor)
            else ctx.director.is_micro_goal_done(ctx.director_world)
        )
        if action_id not in non_progress_actions and actor_micro_done:
            clear_for_actor = getattr(ctx.director, "clear_micro_goal_for_actor", None)
            if callable(clear_for_actor):
                clear_for_actor(ctx.director_world, actor_id)
                next_micro = ctx.director.get_micro_goal_for_actor(
                    ctx.director_world,
                    actor_id,
                    reroll=False,
                )
            else:
                ctx.director.clear_micro_goal()
                next_micro = ctx.director.get_micro_goal(ctx.director_world, reroll=False)
            if next_micro and next_micro != "(MicroGoal なし)":
                print("[MICRO] completed -> next")
        self.on_show_micro()
        self.refresh_hud()

    def set_auto(self, enabled: bool) -> None:
        """自動ステップモードを切り替える"""
        self.ctx.set_auto(enabled)

    @dialogue_service.serialized
    def maybe_run_auto(self) -> None:
        """自動ステップを実行（条件を満たす場合）"""
        ctx = self.ctx
        if dialogue_service.active(ctx.game_state):
            return
        if ctx.game_state.get("auto_step_pending"):
            if ctx.director_world is None:
                ctx.game_state["auto_step_pending"] = False
                return
            self.ai_step_once()
            ctx.game_state["auto_step_pending"] = False
            return
        if ctx.director_world is None:
            return
        if not ctx.auto_enabled:
            return
        last_auto_ts = ctx.game_state.get("last_auto_ts", 0.0)
        if time.monotonic() - last_auto_ts < ctx.AUTO_STEP_INTERVAL_SECONDS:
            return
        self.ai_step_once()

    def read_beliefs(self) -> tuple[str | None, dict]:
        """One consistent snapshot, including during dialogue and world replacement."""
        with dialogue_service.world_lock:
            actor = getattr(self.ctx.game_state.get("active_char"), "name", None)
            return actor, get_subjective_history(self.ctx.director_world, actor)

    def on_show_memories(self) -> None:
        """Director inspection only. Leave speech and provider IDs out of console logs."""
        with dialogue_service.world_lock:
            actor = getattr(self.ctx.game_state.get("active_char"), "name", None)
            records = get_actor_memory_sources(self.ctx.director_world, actor)
        heard = sum(reply is not None for _, reply in records)
        print(f"[Memory] actor={actor} dialogue_heard={heard} operation_progress={len(records) - heard}")
        for memory, reply in records:
            if reply is None:
                print(f"  operation_progress {memory['summary']}")
            else:
                print(f"  dialogue_heard speaker={memory['speaker_id']} at={memory['at']} "
                      f"origin={reply.get('reply_origin') or 'unknown'} "
                      f"utterance_id={memory['source_utterance_id']}")

    @dialogue_service.serialized
    def on_save(self) -> None:
        """ワールド状態を保存する"""
        if self.ctx.director_world is None:
            return
        self._save_director_world(self.ctx.director_world)
        print("[SAVE] world saved")

    def on_load(self) -> None:
        """ワールド状態を読み込む"""
        with dialogue_service.world_lock:
            ctx = self.ctx
            loaded = self._load_director_world(ctx.director_world)
            if loaded is None:
                return
            dialogue_service.end(ctx.game_state, "load")
            ctx.director_world = loaded
            self._ensure_clock(ctx.director_world)
            if isinstance(ctx.director_world, dict):
                ctx.director_world["reload_epoch"] = ctx.director_world.get("reload_epoch", 0) + 1
            ctx.game_state["director_world"] = ctx.director_world
            ctx.game_state["world"] = ctx.director_world
            dialogue_service.restore_view(ctx.game_state, loaded)
            try:
                project_pending_rc_memories(ctx.director_world)
            except Exception as exc:
                # The loaded world is already authoritative. Catch-up failure must
                # not reject the load or trigger an implicit save.
                print(f"[RC Memory] catch-up failed: {exc}")
            try:
                project_pending_rc_beliefs(ctx.director_world)
            except Exception as exc:
                # Existing Memories remain authoritative input for later retries.
                # Belief catch-up must not reject the load or trigger a save.
                print(f"[RC Belief] catch-up failed: {exc}")
            ctx.bump_hud_cache_rev(reason="world_load")
            if ctx.director_hud is not None:
                ctx.director_hud.set_clock(self._director_clock_string(ctx.director_world))
            ctx.director.clear_micro_goal()
            self.on_show_micro()
            self.refresh_hud()
            reload_epoch = (
                ctx.director_world.get("reload_epoch") if isinstance(ctx.director_world, dict) else None
            )
            print(f"[LOAD] world loaded; reload_epoch={reload_epoch}")

    def _invalidate_rc_advisory_and_refresh(self, reason: str) -> None:
        self._rc_advisory_cache_actor_id = None
        self._rc_advisory_display = None
        self._rc_advisory_snapshot = None
        self._rc_affect_rgb = None
        bump = getattr(self.ctx, "bump_hud_cache_rev", None)
        if callable(bump):
            bump(reason=reason)
        else:
            state = self.ctx.game_state
            state["hud_cache_rev"] = state.get("hud_cache_rev", 0) + 1
        self.refresh_hud()

    @dialogue_service.serialized
    def on_rc_advisory_execute(self) -> None:
        """Adopt the displayed RC advisory after rebuilding and revalidating it."""

        if self._rc_advisory_execution_in_progress or dialogue_service.active(self.ctx.game_state):
            return

        actor_obj = self.ctx.game_state.get("active_char")
        actor_id = getattr(actor_obj, "name", None)
        displayed_snapshot = (
            deepcopy(self._rc_advisory_snapshot)
            if self._rc_advisory_cache_actor_id == actor_id
            else None
        )
        if not _is_supported_rc_advisory_execution(displayed_snapshot, actor_id):
            if isinstance(displayed_snapshot, dict) or self._rc_advisory_snapshot is not None:
                try:
                    self._invalidate_rc_advisory_and_refresh("rc_advisory_stale")
                except Exception as exc:
                    if is_hud_debug_enabled():
                        print(f"[HUD_DEBUG] RC advisory stale refresh failed: {exc}")
                self._set_rc_advisory_execution_state_safely(
                    False,
                    "状況が変化したため判断を更新しました",
                )
            else:
                self._set_rc_advisory_execution_state_safely(
                    False,
                    "現在は実行できません",
                )
            return

        self._rc_advisory_execution_in_progress = True
        self._set_rc_advisory_execution_state_safely(False, "再検証中…")
        final_status = "実行に失敗しました"
        force_disabled = False

        try:
            fresh_bundle = build_rc_context_bundle(
                actor_id,
                self.ctx.game_state,
                self.ctx.director,
            )
            fresh_advisory = generate_rc_advisory(fresh_bundle)
            fresh_snapshot = _build_rc_advisory_execution_snapshot(fresh_advisory)
            current_actor = self.ctx.game_state.get("active_char")
            current_actor_id = getattr(current_actor, "name", None)
            if (
                current_actor_id != actor_id
                or fresh_snapshot != displayed_snapshot
            ):
                self._invalidate_rc_advisory_and_refresh("rc_advisory_stale")
                final_status = "状況が変化したため判断を更新しました"
                return

            action_id = fresh_snapshot["preferred_action_id"]
            if not _is_supported_rc_advisory_execution(fresh_snapshot, actor_id):
                self._invalidate_rc_advisory_and_refresh("rc_advisory_unsupported")
                final_status = "現在は実行できません"
                return

            outcome = self._dispatch_action(
                action_id,
                actor_obj=current_actor,
                args=[],
                time_min_override=None,
                source="HUD",
                return_outcome=True,
            )
            if getattr(outcome, "executed", False):
                state = self.ctx.game_state
                active_actor = state.get("active_char")
                active_actor_id = getattr(active_actor, "name", None)
                presentation_is_current = (
                    state.get("hud_last_rendered_rev", -1)
                    == state.get("hud_cache_rev", 0)
                    and state.get("hud_cached_actor_id") == active_actor_id
                )
                if not presentation_is_current:
                    # Compatibility for injected/legacy dispatchers that do not
                    # own the presentation refresh contract.
                    self.refresh_hud()
                spec = self._get_action_spec(action_id)
                action_label = getattr(spec, "label", None) or action_id
                final_status = f"実行しました: {action_label}"
                force_disabled = True
            else:
                if is_hud_debug_enabled():
                    print(
                        "[HUD_DEBUG] RC advisory execution rejected: "
                        f"{getattr(outcome, 'reason', None)}"
                    )
                self._invalidate_rc_advisory_and_refresh("rc_advisory_rejected")
                final_status = "現在は実行できません"
                force_disabled = True
        except Exception as exc:
            if is_hud_debug_enabled():
                print(f"[HUD_DEBUG] RC advisory execution failed: {exc}")
            try:
                self._invalidate_rc_advisory_and_refresh("rc_advisory_execution_error")
            except Exception as refresh_exc:
                if is_hud_debug_enabled():
                    print(
                        "[HUD_DEBUG] RC advisory error refresh failed: "
                        f"{refresh_exc}"
                    )
            final_status = "実行に失敗しました"
            force_disabled = True
        finally:
            self._rc_advisory_execution_in_progress = False
            active_actor = self.ctx.game_state.get("active_char")
            active_actor_id = getattr(active_actor, "name", None)
            enabled = (
                not force_disabled
                and self._rc_advisory_execution_available(
                    active_actor_id,
                    ignore_busy=True,
                )
            )
            self._set_rc_advisory_execution_state_safely(enabled, final_status)

    def on_action_select(self, which: object) -> None:
        """HUD からアクションを選択する"""
        ctx = self.ctx
        if ctx.director_world is None:
            return
        action_id = None
        time_min = None
        action_params = None
        if which == "__recommended__":
            recommended = ctx.game_state.get("hud_cached_recommended") or {}
            action_id = recommended.get("action_id")
            time_min = recommended.get("minutes")
            if action_id:
                cached_actions = ctx.game_state.get("hud_cached_actions", [])
                visible_ids = {aid for aid, _, _ in cached_actions}
                if action_id not in visible_ids:
                    print(f"[HUD] recommended {action_id} no longer visible, skipped")
                    return
        elif isinstance(which, int) and 0 <= which < len(ctx.current_actions):
            action_id, _, time_min = ctx.current_actions[which]
            cached_params = ctx.game_state.get("hud_cached_action_params") or []
            if which < len(cached_params):
                action_params = cached_params[which]
        if not action_id or not isinstance(action_id, str) or not action_id.strip():
            print(f"[HUD] invalid action_id={action_id!r} (empty)")
            return
        if any(not char.isascii() for char in action_id):
            print(f"[HUD] invalid action_id={action_id!r} (non-ascii)")
            return
        spec = self._get_action_spec(action_id)
        print(
            f"[HUD] which={which} action_id={action_id} "
            f"spec={'OK' if spec else 'NONE'}"
        )
        if spec is None:
            print(f"[HUD] invalid action_id={action_id!r} (spec missing)")
            return
        actor = ctx.game_state.get("active_char")
        dispatch_args = []
        if action_id == "move_to_location" and isinstance(action_params, dict):
            destination = action_params.get("destination")
            if isinstance(destination, str) and destination:
                dispatch_args = [destination]
        self._dispatch_action(
            action_id,
            actor_obj=actor,
            args=dispatch_args,
            time_min_override=time_min,
            source="HUD",
        )

    @dialogue_service.serialized
    def _on_debug_location_change(self, new_location: str) -> None:
        """Debug dropdown で location が変更されたとき"""
        ctx = self.ctx
        if dialogue_service.active(ctx.game_state):
            return
        actor_id, _action_mode = self._active_actor_mode()
        sync_actor_view_to_legacy(ctx.director_world, ctx.game_state, actor_id)
        old = ctx.game_state.get("current_location", "")
        if new_location == old:
            return
        if actor_id:
            set_actor_location(ctx.director_world, actor_id, new_location)
        ctx.game_state["current_location"] = new_location
        sync_actor_view_to_legacy(ctx.director_world, ctx.game_state, actor_id)
        if is_hud_debug_enabled():
            print(f"[HUD_DEBUG] location: {old!r} -> {new_location!r}")
        ctx.bump_hud_cache_rev(reason="location_change")
        self.refresh_hud()

    def on_mode_dropdown(self, new_mode: str) -> None:
        """モードを切り替える"""
        ctx = self.ctx
        if not ctx.director.set_mode(new_mode):
            return
        ctx.director_hud.set_mode(ctx.director.mode)
        ctx.bump_hud_cache_rev(reason="mode_change")
        print(f"[Director] mode -> {new_mode}")
        self.on_show_micro()
        self.refresh_hud()

    def on_actor_mode_dropdown(self, new_mode: str) -> None:
        """Demo/debug HUDでactive actorのActorModeを切り替える。"""
        ctx = self.ctx
        if ctx.director_world is None:
            return
        actor_id, old_mode = self._active_actor_mode()
        if not actor_id or new_mode == old_mode:
            return
        set_actor_mode = getattr(ctx.director, "set_actor_mode", None)
        if not callable(set_actor_mode):
            return
        if not set_actor_mode(ctx.director_world, actor_id, new_mode):
            return
        ctx.bump_hud_cache_rev(reason="actor_mode_change")
        print(f"[Director] actor_mode[{actor_id}] -> {new_mode}")
        self.refresh_hud()

    def _get_injectable_discoveries(self, actor_id: str | None = None) -> list[str]:
        """Return HUD_DEBUG discovery IDs for the active actor."""
        ctx = self.ctx
        if ctx.director is None:
            return []
        if actor_id is None:
            actor_id, _mode = self._active_actor_mode()

        catalog_for_actor = getattr(ctx.director, "actor_discovery_catalog", None)
        if callable(catalog_for_actor):
            discovered = catalog_for_actor(actor_id)
            if isinstance(discovered, list) and discovered:
                return list(discovered)

        rules = ctx.director.affordance_rules().get("discovery_rules", [])
        seen: set[str] = set()
        disc_ids: list[str] = []
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            disc_id = rule.get("creates_discovery")
            if isinstance(disc_id, str) and disc_id and disc_id not in seen:
                seen.add(disc_id)
                disc_ids.append(disc_id)
        return disc_ids

    def _on_debug_inject_discovery(self, discovery_id: str) -> None:
        """Debug: discovery を直接注入して HUD を更新する。"""
        ctx = self.ctx
        if ctx.director_world is None:
            return
        from src.affordance_bridge import evaluate_opportunities
        actor_id, action_mode = self._active_actor_mode()
        ok = inject_actor_discovery(ctx.director_world, actor_id, discovery_id)
        sync_actor_view_to_legacy(ctx.director_world, ctx.game_state, actor_id)
        print(f"[HUD_DEBUG] inject_discovery({discovery_id!r}) -> {'NEW' if ok else 'already exists'}")
        if ok:
            aff_state = ctx.director_world.get("affordances", {})
            print(f"[HUD_DEBUG]   discoveries={aff_state.get('discoveries', [])}")
            print(f"[HUD_DEBUG]   spent_opp={aff_state.get('spent_opportunities', set())}")
            opp_rules = ctx.director.affordance_rules().get("opportunity_rules", [])
            if opp_rules:
                opps = evaluate_opportunities(
                    ctx.director_world, ctx.game_state,
                    opp_rules, mode=action_mode,
                )
                print(f"[HUD_DEBUG]   visible_opps={[o['action_id'] for o in opps]}")
            ctx.bump_hud_cache_rev(reason="debug_inject_discovery")
            self.refresh_hud()

    def bind_to_hud(self) -> None:
        """コールバックを DirectorHUD にバインドする"""
        hud = self.ctx.director_hud
        if hud is None:
            return
        hud.on_auto_action = self.ai_step_once
        hud.on_ai_step = self._request_auto_step
        hud.on_toggle_auto = self.set_auto
        hud.on_reroll = self.on_reroll
        hud.on_save = self.on_save
        hud.on_load = self.on_load
        hud.on_show_memories = self.on_show_memories
        hud.read_beliefs = self.read_beliefs
        hud.on_show_micro = self.on_show_micro
        hud.on_action_select = self.on_action_select
        hud.on_rc_advisory_execute = self.on_rc_advisory_execute

        # Demo/debug ActorMode dropdown
        actor_mode_hud = getattr(
            hud,
            "show_actor_mode_control",
            is_hud_debug_enabled() or is_hud_demo_enabled(),
        )
        if actor_mode_hud:
            actor_id, _mode = self._active_actor_mode()
            available_actor_modes = getattr(self.ctx.director, "available_actor_modes", None)
            modes = (
                available_actor_modes(actor_id)
                if callable(available_actor_modes)
                else self.ctx.director.available_modes()
            )
            hud.set_actor_modes(
                modes,
                on_change=self.on_actor_mode_dropdown,
            )

        # Debug-only location dropdown + discovery injection
        debug_hud = getattr(
            hud,
            "show_debug_controls",
            is_hud_debug_enabled(),
        )
        if debug_hud:
            locs = self.ctx.game_state.get("available_locations", [])
            if locs:
                hud.set_location_options(locs)
            hud.set_location_change_callback(self._on_debug_location_change)

            actor_id, _mode = self._active_actor_mode()
            disc_ids = self._get_injectable_discoveries(actor_id)
            if disc_ids:
                hud.set_discovery_options(disc_ids)
            else:
                print("[HUD_DEBUG] WARNING: no injectable discoveries found")
            hud.on_inject_discovery = self._on_debug_inject_discovery

            # Startup affordance summary
            aff = self.ctx.director.affordance_rules()
            dr_count = len(aff.get("discovery_rules", []))
            opp_count = len(aff.get("opportunity_rules", []))
            lr_count = len(aff.get("label_rules", []))
            cf_count = len(aff.get("canonical_facts", {}))
            print(f"[HUD_DEBUG] affordances loaded: "
                  f"discovery_rules={dr_count} opportunity_rules={opp_count} "
                  f"label_rules={lr_count} canonical_facts={cf_count}")
            print(f"[HUD_DEBUG] injectable discoveries={disc_ids}")
            if self.ctx.director_world:
                flags = self.ctx.director_world.get("flags", {})
                print(f"[HUD_DEBUG] world.flags={flags}")
