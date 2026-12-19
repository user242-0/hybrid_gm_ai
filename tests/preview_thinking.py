"""3d-1 walkthrough. Transcribed speech and scripted beliefs, in memory only."""
import os
import tkinter as tk
from tkinter.scrolledtext import ScrolledText

from src.game_command import GameCommand
from src.game_command_service import GameCommandService
from src.init_state import init_game_state
from src.rc_belief import get_subjective_history, project_pending_rc_beliefs
from src.rc_interpretation import build_interpretation_input
from src.rc_memory import record_actor_memory, project_pending_rc_memories
from src.simulation_utils import minutes_to_clock
from src.ui.action_pipeline import ActionPipeline
from src.ui.director_hud import DirectorHUD
from src.world_access import world_minutes

ACTOR = "刑事"
# 3c screenshot transcription, Dec 5–6. IDs, clock and grouping are for replay.
PAIRS = (
    ("お時間取って頂きありがとうございます。事件当日のことで覚えていることは？",
     "はい。スマホで上司にメールを送って、帰ろうとしたんです。その直後に、大きな物音がして……。送信履歴には、夜の9時12分って残ってます。"),
    ("先ほどはありがとうございました。少し落ち着きましたか？",
     "はい、少し落ち着きました。まだちょっと緊張してますけど……お気遣いありがとうございます。"),
    ("何か飲み物でも買ってきましょうか？温かいコーヒーでも。",
     "ありがとうございます。じゃあ、温かいコーヒーをお願いしてもいいですか？"),
    ("ブラックでいいですか？事件についてですが、犯人の顔、あるいは怪しい人影なんかは見ていませんか？",
     "はい、ブラックでお願いします。ありがとうございます。顔や人影については、はっきりしたことは言えません。確かに覚えているのは、上司にメールを送った直後に、大きな物音がしたことです。"),
    ("なるほど。送信時刻は9:12PMで本当に間違いありませんか？",
     "はい。スマホの送信履歴には、夜の9時12分と残っています。"),
    ("とりあえず、そのメール、スクショを共有して頂けますか？差し支えなければ、前後のやりとりも含めて。ちょっと気になるところがありまして。",
     "21時12分の送信履歴なら、ここでお見せできます。スクショをお渡しするのは、前後のやりとりも含めて、会社に確認してからでもいいですか？"),
)


def replay_world():
    rows = []
    world = {"clock_min": 1608, "dialogue_history": [
        {"session_id": "demo", "actor_id": ACTOR, "witness_id": "witness_a",
         "status": "ended", "utterances": rows}]}
    record_actor_memory(world, {
        "schema_version": "rc_memory_v0.1", "kind": "operation_progress",
        "memory_id": "memory:刑事:demo", "source_event_id": "demo", "actor_id": ACTOR,
        "memory_key": "first_inquiry_target_selected", "summary": "最初の聞き込み先を選んだ",
    })
    for pair in PAIRS:
        for text, speaker, listener in zip(pair, (ACTOR, "witness_a"), ("witness_a", ACTOR)):
            order = len(rows) + 1
            rows.append(dict(session_id="demo", utterance_id=f"demo:{order}", order=order, at=0,
                             speaker_id=speaker, listener_id=listener, text=text))
    project_pending_rc_memories(world)
    project_pending_rc_beliefs(world)
    return world


def scripted_reply(data):
    """Only used with replay_world. The real game has no default interpretation."""
    if not data["beliefs"]:
        return {"proposals": [
            dict(proposition="私は、あの人に一息つく間をあげられた。", value=None,
                 confidence=None, status="active", source_memory_ids=["M3", "M4", "M5"],
                 source_revision_ids=[], reason="コーヒーを勧めた。ブラックでいいか、返事を待たずに犯人の顔を聞いている。"),
            dict(proposition="メールの送信時刻は21時12分だった。", value=True,
                 confidence=0.8, status="active", source_memory_ids=["M2", "M6"],
                 source_revision_ids=[], reason="二度聞いた。どちらも同じ時刻だった。"),
        ]}
    for bid, item in data["beliefs"].items():
        row = item["revisions"][-1]
        if row["value"] is True:
            return {"proposals": [dict(
                belief_id=bid, expected_revision_id=row["revision_id"],
                proposition=row["proposition"], value=None, confidence=None, status="active",
                source_memory_ids=["M7"], source_revision_ids=[row["revision_id"]],
                reason="二度聞いて、二度確かめた気になっていた。あの人は「お見せできます」と言った。私はまだ見ていない。",
            )]}
    return {"proposals": []}


class PreviewPipeline(ActionPipeline):
    def _record_action_log(self, **kwargs):
        pass

    def _emit_scene_graph(self, *args, **kwargs):
        pass


def build_preview():
    world = replay_world()
    state = init_game_state()
    state.update(world=world, director_world=world)
    service = GameCommandService(state, PreviewPipeline(state, think_mock=scripted_reply))
    hud = DirectorHUD("GM-AI   /   Session 62-B-3d-1     六問答のあとで　｜　固定Mock・通信なし・保存なし")
    hud.root.minsize(820, 520)
    hud.root.geometry(f"{min(1160, hud.root.winfo_screenwidth() - 40)}x"
                      f"{min(720, hud.root.winfo_screenheight() - 100)}")
    hud.read_beliefs = lambda: (ACTOR, get_subjective_history(world, ACTOR))
    left, right = hud.operational_pane, hud.intelligence_pane
    # Keep the actual IP belief widgets and its history window. Hide unrelated commands.
    for widget in left.pack_slaves() + right.pack_slaves():
        if widget not in (hud.intelligence_heading_label, hud.belief_heading.master.master):
            widget.pack_forget()
    hud.intelligence_heading_label.configure(text="刑事の認識　 /　固定応答の例")
    bg, ink, mint, gold = "#101920", "#e7edf5", "#81e0ca", "#ffd28a"
    font = ("TkDefaultFont", 11)
    left.configure(bg=bg)
    right.configure(bg=bg)
    hud.intelligence_heading_label.configure(bg=bg)
    hud.belief_heading.master.master.configure(bg=bg)
    hud.belief_heading.master.configure(bg=bg)
    hud.belief_heading.configure(bg=bg, fg=mint)
    hud.belief_text.configure(bg="#192935", fg=ink, font=font)

    def label(parent, text, color=ink, size=11):
        item = tk.Label(parent, text=text, bg=bg, fg=color, font=("TkDefaultFont", size, "bold"),
                        anchor="w", justify="left")
        item.pack(fill="x", padx=14, pady=7)
        return item

    def area(parent):
        widget = ScrolledText(parent, font=font, relief="flat", bg="#192935", fg=ink,
                              wrap="char", width=1, height=1, padx=14, pady=10, spacing2=4)
        widget.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        widget.tag_configure("rc", foreground=mint)
        widget.tag_configure("other", foreground=gold)
        return widget

    label(left, "六問答のあとで", mint, 16)
    label(left, "経験 7件　 /　画面から転記した六問答と再現用の操作記録")
    speech = area(left)
    data = build_interpretation_input(world, ACTOR)
    for key, item in data["experiences"].items():
        speech.insert("end", f"{key}    刑事\n", "rc")
        speech.insert("end", item.get("said", item.get("summary")) + "\n")
        if "heard" in item:
            speech.insert("end", "証人A\n", "other")
            speech.insert("end", item["heard"] + "\n")
        speech.insert("end", "\n")
    speech.configure(state="disabled")
    when = label(right, "", mint, 13)
    button = tk.Button(right, text="考える　＋5分", font=("TkDefaultFont", 12, "bold"),
                       bg=mint, fg=bg, relief="flat", pady=7)
    button.pack(fill="x", padx=12, pady=5)
    label(right, "思考の記録　 /　ゲーム内時刻は再現用", gold)
    log = area(right)

    def refresh():
        hud._refresh_beliefs(force=True)
        hud.belief_text.configure(height=6)
        history = get_subjective_history(world, ACTOR)
        count = sum(len(item["revisions"]) for item in history.values())
        when.configure(text=f"{minutes_to_clock(world_minutes(world))}    認識 {len(history)}件　履歴 {count}件")
        log.configure(state="disabled")
        log.update_idletasks()
        log.see("end")

    def step():
        out = service.execute(GameCommand("think", ACTOR, source="HUD")).action_outcome
        log.configure(state="normal")
        if not out.executed:
            log.insert("end", f"反映なし　{out.reason}\n", "other")
        else:
            background = {"wait": "待機 5分", "observe": "観察 3分", None: "行動なし"}
            during = background[out.value["background"]]
            log.insert("end", f"{minutes_to_clock(world_minutes(world))}　刑事が考える間に愉快犯は{during}\n", "rc")
            history = get_subjective_history(world, ACTOR)
            if not out.value["changes"]:
                log.insert("end", "認識に変化なし。\n\n")
            for change in out.value["changes"]:
                row = history[change["belief_id"]]["revisions"][-1]
                operation = "形成" if change["outcome"] == "created" else "更新"
                log.insert("end", f"#{row['sequence']}  {operation}　{row['proposition']}\n", "other")
                log.insert("end", row["reason"] + "\n\n")
        refresh()

    button.configure(command=step)
    log.insert("end", "「考える」を押すたびに、刑事はこの時点の経験と認識を一度だけ読み返します。\n\n")
    refresh()
    return hud, button


if __name__ == "__main__":
    os.environ.update(HUD_INTELLIGENCE_PANEL="1", HUD_DEBUG="0", HUD_DEMO="0", GM_USE_STUB="1")
    preview, _ = build_preview()
    preview.root.mainloop()
