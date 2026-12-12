"""Manual, offline IP walkthrough. Only the temporary YAML file is written."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import ttk

import yaml

from src.rc_belief import BeliefChange, apply_subjective_belief, get_subjective_history
from src.rc_memory import project_pending_rc_memories
from src.ui.director_hud import DirectorHUD


def build_preview(directory):
    actor = "刑事"
    path = Path(directory) / "director_world.yml"
    world = {"clock_min": 432, "dialogue_history": [{
        "actor_id": actor, "witness_id": "witness_a", "session_id": "demo",
        "utterances": [
            {"session_id": "demo", "utterance_id": "demo:1", "order": 1, "at": 432,
             "speaker_id": actor, "listener_id": "witness_a", "text": "少し休みますか？"},
            {"session_id": "demo", "utterance_id": "demo:2", "order": 2, "at": 432,
             "speaker_id": "witness_a", "listener_id": actor, "text": "少しだけ。", "reply_origin": "mock"},
        ],
    }]}
    memory, = project_pending_rc_memories(world)
    hud = DirectorHUD("3b 動作確認用 ｜ 架空の認識・通信なし・一時保存のみ")
    hud.read_beliefs = lambda: (actor, get_subjective_history(world, actor))
    hud.set_actor_mode(actor, "WITNESS")
    # No runtime, scheduler, live gateway, or user Job callbacks.
    pane = hud.operational_pane
    controls = ttk.Frame(pane)
    controls.pack(before=pane.winfo_children()[0], fill="x", padx=8, pady=8)
    label = ttk.Label(controls)
    label.pack(side="left")
    button = ttk.Button(controls)
    button.pack(side="right")
    last = None

    def steps():
        nonlocal last, world
        for name, value, confidence, status in [
            ("形成", True, 0.4, "active"), ("強化", True, 0.7, "active"),
            ("維持", True, 0.7, "active"), ("保留", None, None, "active"),
            ("撤回", None, None, "withdrawn"), ("復活", False, 0.6, "active"),
        ]:
            last = apply_subjective_belief(world, BeliefChange(
                actor, "私は質問を急ぎすぎた", value, confidence, f"動作確認用の{name}",
                status=status, source_memory_ids=(memory["memory_id"],),
                belief_id=last["belief_id"] if last else None,
                expected_revision_id=last["revision_id"] if last else None,
                source_revision_ids=(last["revision_id"],) if last else (),
            ))
            yield name
        path.write_text(yaml.safe_dump(world, allow_unicode=True, sort_keys=False), encoding="utf-8")
        yield "一時Save"
        world = {}
        yield "空の世界"
        world = yaml.safe_load(path.read_text(encoding="utf-8"))
        yield "再Load"

    sequence = steps()

    def advance():
        name = next(sequence)
        rows = get_subjective_history(world, actor).get(last["belief_id"], {}).get("revisions", [])
        label.configure(text=f"テスト用 ｜ {name} ｜ Revision {len(rows)}件")
        button.configure(text="次へ", command=advance)
        if name == "再Load":
            button.configure(text="確認終了", command=hud.destroy)
        hud._refresh_beliefs()

    advance()
    return hud, button


if __name__ == "__main__":
    os.environ.update(HUD_INTELLIGENCE_PANEL="1", HUD_DEBUG="0", HUD_DEMO="0", GM_USE_STUB="1")
    with TemporaryDirectory() as temp:
        preview, _ = build_preview(temp)
        preview.root.mainloop()
