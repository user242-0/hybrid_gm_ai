"""Offline 3c walkthrough. Default: fictional data. --world only inspects a local YAML."""
import argparse
import json
from pathlib import Path
from copy import deepcopy

import yaml

from src.rc_belief import get_subjective_history
from src.rc_interpretation import (
    build_interpretation_input, build_performance_input, interpret_once,
)
from src.rc_memory import (
    RC_MEMORY_KIND, RC_MEMORY_SCHEMA_VERSION, project_pending_rc_memories, record_actor_memory,
)


ACTOR = "愉快犯"
DIRECTION = {ACTOR: ("あなたは他人の笑顔を見るのが好きです。そして同じくらい、他人の時間を奪うのが好きです",)}
DETOUR = "待ち合わせ場所を伝える前に、相手に三つの謎を解いてもらった。"
DIRECT = "待ち合わせ場所をすぐに伝えた。"


def stage(world, direction):
    """Scripted performance and a fictional, completed Operation. No runtime actions."""
    acting = build_performance_input(world, ACTOR, traits_by_actor=direction)
    action = DETOUR if acting["traits"] else DIRECT
    event = "operation_transition:preview:meeting"
    memory = record_actor_memory(world, {
        "schema_version": RC_MEMORY_SCHEMA_VERSION, "kind": RC_MEMORY_KIND,
        "actor_id": ACTOR, "source_event_id": event, "memory_id": f"memory:{ACTOR}:{event}",
        "memory_key": "meeting_arranged", "summary": action,
    })
    if not memory or memory["summary"] != action:
        raise ValueError("Preview requires a fresh world")
    return action


def scripted_reflection(data):
    """The two replies are deliberately scripted. No hidden direction is consulted."""
    experience = data["experiences"]["M1"]
    if experience["summary"] != DETOUR:
        return {"reason": "今のところ考えは変わらない。"}
    return {
        "proposition": "私は相手を待たせるのを楽しんでいたのかもしれない",
        "value": True, "confidence": 0.4, "status": "active",
        "reason": "場所を伝えるだけなのに、わざわざ謎を三つも出した。",
        "source_memory_ids": ["M1"], "source_revision_ids": [],
    }


def alternate_reflection(data):
    """Same event, different interpretation. Both possibilities are author-written."""
    response = scripted_reflection(data)
    if "proposition" not in response:
        return response
    return {
        **response,
        "proposition": "相手に謎解きを楽しんでほしかった",
        "reason": "伝言を遊びに変えていた。",
    }


def walkthrough():
    def proposition(state, result):
        history = get_subjective_history(state, ACTOR)[result["belief_id"]]
        return history["revisions"][-1]["proposition"]

    print("3c ｜ 架空の行動と固定応答によるMock実験 ｜ 通信・ファイル書き込みなし")
    for direction in ({}, DIRECTION):
        world = {}
        before = build_interpretation_input(world, ACTOR)
        stage(world, direction)
        after = build_interpretation_input(world, ACTOR)
        print("\n演技指示", "あり" if direction else "なし")
        print("行動前の経験", len(before["experiences"]), "件")
        print("行動後の経験 M1", after["experiences"]["M1"]["summary"])
        branch = deepcopy(world)
        result = interpret_once(world, ACTOR, mock=scripted_reflection)
        print("固定応答", result["outcome"], result["reason"])
        if result["outcome"] == "created":
            print("保存した仮説", proposition(world, result))
            other = interpret_once(branch, ACTOR, mock=alternate_reflection)
            print("同じ経験を別の固定応答で解釈", proposition(branch, other))
        print("自己解釈に渡した項目", ", ".join(after))

    # Hold the experience constant and change only the acting direction.
    first = build_performance_input(world, ACTOR, traits_by_actor=DIRECTION)
    before = build_interpretation_input(world, ACTOR)
    second = build_performance_input(world, ACTOR, traits_by_actor={})
    after = build_interpretation_input(world, ACTOR)
    if first == second:
        raise RuntimeError("Acting inputs must differ")
    same = before == after
    print("\n経験・認識を固定して人格設定だけ変更 → 自己解釈入力", "一致" if same else "不一致")
    if not same:
        raise RuntimeError("Unexpected input difference")


def inspect_world(path, actor, show):
    world = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    if not isinstance(world, dict) or not {"actor_memories", "dialogue_history", "actor_beliefs"} & world.keys():
        raise ValueError("director_world.yml を指定してください")
    project_pending_rc_memories(world)  # disposable in-memory copy only
    data = build_interpretation_input(world, actor)
    pairs = sum("heard" in item for item in data["experiences"].values())
    revisions = sum(len(item["revisions"]) for item in data["beliefs"].values())
    print(f"読取専用 ｜ 経験 {len(data['experiences'])} 件（うち問答 {pairs} 件）"
          f" ｜ 主観的認識 {len(data['beliefs'])} 件 ｜ 履歴 {revisions} 件")
    if show:
        print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--world", type=Path, help="読取専用の director_world.yml")
    parser.add_argument("--actor", default="刑事")
    parser.add_argument("--show-input", action="store_true", help="本人の発言・認識の本文を端末に表示")
    args = parser.parse_args()
    if args.world:
        inspect_world(args.world, args.actor, args.show_input)
    else:
        walkthrough()
