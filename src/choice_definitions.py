from src.choice_model import Choice
from src.dialogue_service import START_ACTION, contact_operation
from src.location_graph import MOVE_ACTION_ID, list_move_actions

import yaml
import numpy as np
from pathlib import Path

RULES_DIR = Path("data/rules")

# --- 旧キー互換マップ（日本語 → 英語action_id） ---
# ログやセーブデータに日本語キーが残っている場合の変換用
LEGACY_KEY_MAP = {
    "探索する": "explore",
    "進む": "move_forward",
    "休む": "rest",
    "攻撃する": "attack",
    "戦う": "engage_combat",
    "戦わない": "avoid_combat",
    "ただ、受け入れる": "accept_attack",
    "石像に話す": "talk_to_statue",
    "石像に話す（クールダウン）": "talk_to_statue_cooldown",
    "NPCが話す": "npc_speak",
    "カード生成イベント": "generate_card",
    "感情を設定する": "set_emotion",
}


def resolve_action_key(key: str) -> str:
    """旧キー（日本語）を新action_id（英語）に変換"""
    return LEGACY_KEY_MAP.get(key, key)


def get_available_choices(actor, game_state):
    """
    action_definitionsからUI表示可能なアクションを自動生成。
    - ui_visible=True のもののみ表示
    - requirements_checker を通るもののみ
    - heartからemotion_axis/valueを取得
    """
    from src.requirements_checker import RequirementsChecker
    from src.action_definitions import get_action_specs

    checker = RequirementsChecker(game_state, actor)
    specs = get_action_specs()

    available = []
    for action_id, spec in specs.items():
        # UI非表示はスキップ
        if not spec.ui_visible:
            continue

        # NPC／プレイヤーの区分をチェック
        available_to = spec.available_to or []
        if actor.is_npc and "npc" not in available_to:
            continue
        if not actor.is_npc and "player" not in available_to:
            continue

        # heartからemotion情報を取得
        heart = spec.heart or {"axis": "green", "value": 50}
        emotion_axis = heart.get("axis", "green")
        emotion_value = heart.get("value", 50)

        # Choice インスタンスを生成（labelとaction_keyを分離）
        # actor_idをスナップショットして、実行時に使う
        actor_id = getattr(actor, "name", None)
        params = {}
        if action_id == "switch_character":
            party = game_state.get("party", {})
            if isinstance(party, dict):
                for candidate_name, candidate in party.items():
                    if candidate is actor or candidate_name == actor_id:
                        continue
                    params["target_name"] = candidate_name
                    break

        choice = Choice(
            label=spec.label,
            action_key=action_id,  # 英語の内部ID
            emotion_axis=emotion_axis,
            emotion_value=emotion_value,
            requirement_keys=spec.requirements,
            actor_id=actor_id,
            params=params,
        )

        # 実行条件を満たすか
        if choice.is_available(checker):
            available.append(choice)

    actor_id = getattr(actor, "name", None)
    world = game_state.get("director_world")
    if not isinstance(world, dict):
        world = game_state.get("world")
    for record in list_move_actions(world, game_state, actor_id):
        params = record.get("params")
        if not isinstance(params, dict):
            continue
        available.append(
            Choice(
                label=record.get("label") or "移動する",
                action_key=MOVE_ACTION_ID,
                emotion_axis="blue",
                emotion_value=100,
                requirement_keys=None,
                actor_id=actor_id,
                params=params,
            )
        )

    spec = specs.get(START_ACTION)
    if spec:
        for witness_id in game_state.get("dialogue_npcs", {}):
            if contact_operation(game_state, actor_id, witness_id):
                available.append(Choice(spec.label, START_ACTION, "blue", 120,
                                        actor_id=actor_id, params={"witness_id": witness_id}))
    return available


def choice_dispatch_args(choice: Choice) -> list[str]:
    params = getattr(choice, "params", None)
    if choice.action_key == START_ACTION and isinstance(params, dict):
        witness_id = params.get("witness_id")
        return [witness_id] if isinstance(witness_id, str) else []
    if choice.action_key == MOVE_ACTION_ID and isinstance(params, dict):
        destination = params.get("destination")
        if isinstance(destination, str) and destination:
            return [destination]
    if choice.action_key == "switch_character" and isinstance(params, dict):
        target_name = params.get("target_name")
        if isinstance(target_name, str) and target_name:
            return [target_name]
    return []


##以下、features.yaml,行動.yaml(W_action含む)を実装した時に追加
def load_features():
    y = yaml.safe_load((RULES_DIR / "features.yaml").read_text(encoding="utf-8"))
    return [f["id"] for f in y["features"]], y.get("rgb_mode", "floats_0_1")

def load_action_def(name: str):
    y = yaml.safe_load((RULES_DIR / "actions" / f"{name}.yaml").read_text(encoding="utf-8"))
    return y  # {base_rgb, mixing{alpha,beta,gamma}, features, W_action{R,G,B}, ...}

def compute_ctx_rgb(action_def, f_context_vec):
    W = np.stack([action_def["W_action"]["R"],
                  action_def["W_action"]["G"],
                  action_def["W_action"]["B"]], axis=0)  # 3×K
    return (W @ np.array(f_context_vec)).tolist()

def mix_rgb(base, heart, ctx, mixing):
    v = (np.array(base)*mixing["alpha"] +
         np.array(heart)*mixing["beta"] +
         np.array(ctx)*mixing["gamma"])
    return np.clip(v, 0.0, 1.0).tolist()
