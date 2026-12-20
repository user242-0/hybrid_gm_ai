"""Two explicitly requested RC reflections, isolated from Jobs and normal gameplay."""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys
import tkinter as tk
from tkinter import messagebox, ttk, filedialog
from tkinter.scrolledtext import ScrolledText
from queue import Empty, Queue
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from preview_thinking import PreviewPipeline, replay_world
from src.game_command_service import GameCommandService
from src.init_state import init_game_state
from src.rc_belief import get_subjective_history
from src.rc_reflection import ACTOR, LIMIT, RULES, ReflectionSession
from src.simulation_utils import minutes_to_clock
from src.ui.director_hud import format_belief_history, format_current_beliefs
from src.utility import llm_gateway as gateway
from src.utility.llm_policy import SafetyError, UNIT
from src.world_access import world_minutes

BG, PANEL, INK, MINT, GOLD = "#101920", "#192935", "#e9eff5", "#81e0ca", "#ffd28a"


def experiment():
    state = init_game_state()
    world = replay_world()
    state.update(world=world, director_world=world)
    return ReflectionSession(GameCommandService(state, PreviewPipeline(state)))


def packet_text(data):
    return RULES + "\n\n" + json.dumps(data, ensure_ascii=False, indent=2)


def report(session):
    return json.dumps(dict(experiment="Session62-B-3d-2", source="OpenAI / gpt-6.1-terra",
                           scenario="六問答の転記・再現時刻", decisions=session.records,
                           beliefs=get_subjective_history(session.world, ACTOR)), ensure_ascii=False, indent=2)


def describe(offer, amount, data):
    p, r = offer["pricing"], offer["request"]
    rates = p["rates"][offer["model"]]
    return (f"OpenAI  /  {offer['model']}　実通信 1 回\n"
            f"六問答・操作記録・過去の認識 {len(data['beliefs'])}件と判断要約 {len(data['previous_reviews'])}件を"
            "入力計測と生成に送ります。通信後の形式不備でも費用が発生し得ます。\n\n"
            f"料金確認日 {offer['checked_on']}　期限 {p['valid_until']}\n"
            f"標準料金（米ドル／100万トークン）\n入力 {rates['input']}　読出 {rates['cached']}　"
            f"30分書込 {rates['written']}　出力 {rates['output']}\n"
            f"上限　入力 {r['max_input']}　出力 {r['max_output']}\n"
            f"内部換算 1ドル {p['yen_per_usd']}円 × {p['cost_factor']} × 余裕 {p['margin']}\n"
            f"この1回の最大予約額　{amount / UNIT:.6f} 円\n\n"
            "送信内容・料金と換算条件を確認し、今回の通信を許可しますか？")


def _panel(parent):
    return tk.Frame(parent, bg=BG)


def _label(parent, value, color=MINT, size=12):
    label = tk.Label(parent, text=value, bg=BG, fg=color, anchor="w", justify="left",
                     font=("TkDefaultFont", size, "bold"))
    label.pack(fill="x", pady=5)
    return label


def _area(parent, height=4):
    view = ScrolledText(parent, bg=PANEL, fg=INK, wrap="char", width=1, height=height,
                        font=("TkDefaultFont", 11), relief="flat", padx=12, pady=10, spacing2=4)
    view.pack(fill="both", expand=True)
    view.tag_configure("rc", foreground=MINT)
    view.tag_configure("gold", foreground=GOLD)
    return view


def _replace(view, text):
    view.configure(state="normal")
    view.delete("1.0", "end")
    view.insert("end", text)
    view.configure(state="disabled")


class Observer:
    def __init__(self, root, live=False):
        self.root, self.live = root, live
        self.session = experiment()
        self.done = Queue()
        self.busy = False
        self.turn = None
        root.title("GM-AI  /  Session 62-B-3d-2     もう一度、読み返す")
        root.configure(bg=BG)
        root.geometry(f"{min(1180, root.winfo_screenwidth()-50)}x{min(780, root.winfo_screenheight()-110)}")
        root.minsize(820, 520)
        root.protocol("WM_DELETE_WINDOW", self.close)
        bar = _panel(root)
        bar.pack(fill="x", padx=16, pady=(8, 0))
        _label(bar, "六問答のあとで　 /　 刑事の再考", INK, 16)
        self.status = _label(bar, "実通信待機中　｜　ボタンを押すたびに送信前の確認があります" if live
                             else "送信内容の確認用　｜　通信なし・固定回答なし・セーブ原本は使用しません", GOLD, 11)
        body = _panel(root)
        body.pack(fill="both", expand=True, padx=14, pady=10)
        body.columnconfigure(0, weight=1, uniform="half")
        body.columnconfigure(1, weight=1, uniform="half")
        body.rowconfigure(0, weight=1)
        tabs = ttk.Notebook(body)
        tabs.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        panes = []
        for name in ("経験 7件", "今回の入力", "送信した入力", "認識の履歴"):
            pane = _panel(tabs)
            tabs.add(pane, text=name)
            panes.append(_area(pane))
        self.memory, self.packet, self.sent, self.history = panes
        self.tabs = tabs
        for key, item in self.session.preview()["experiences"].items():
            self.memory.insert("end", key + "　刑事\n", "rc")
            self.memory.insert("end", item.get("said", item.get("summary")) + "\n")
            if "heard" in item:
                self.memory.insert("end", "証人A\n", "gold")
                self.memory.insert("end", item["heard"] + "\n")
            self.memory.insert("end", "\n")
        self.memory.configure(state="disabled")
        _replace(self.sent, "まだ通信していません。")
        right = _panel(body)
        right.grid(row=0, column=1, sticky="nsew")
        self.when = _label(right, "")
        self.current = _area(right, 3)
        controls = _panel(right)
        controls.pack(fill="x", pady=8)
        self.save = ttk.Button(controls, text="記録を書き出す", command=self.export, state="disabled")
        self.save.pack(side="right", fill="y", padx=(6, 0))
        self.button = tk.Button(controls, text="考える　＋5分　 /　 実通信" if live else "今回の入力を見る",
                                bg=MINT, fg=BG, font=("TkDefaultFont", 12, "bold"),
                                relief="flat", pady=6, command=self.step)
        self.button.pack(fill="x", expand=True)
        _label(right, "判断と理由　 /　 ゲーム内時刻は再現用", GOLD, 11)
        self.log = _area(right, 8)
        self.refresh()
        _replace(self.log, "1回目　六問答と操作記録を読み、判断と理由を残します。\n\n"
                 "2回目　同じ経験に前回の判断と理由を加え、もう一度考えます。\n\n"
                 "判断が変わらなくても5分経過します。記録は画面を閉じる前に書き出せます。")

    def refresh(self):
        histories = get_subjective_history(self.session.world, ACTOR)
        count = sum(len(b["revisions"]) for b in histories.values())
        self.when.configure(text=f"{minutes_to_clock(world_minutes(self.session.world))}　"
                            f"思考 {len(self.session.records)}回　認識 {len(histories)}件　履歴 {count}件")
        _replace(self.current, format_current_beliefs(histories))
        _replace(self.history, format_belief_history(histories))
        if self.session.attempts < LIMIT:
            self.data = self.session.preview()
            _replace(self.packet, packet_text(self.data))
        else:
            _replace(self.packet, "今回の観察は終了しました。「送信した入力」で各回の内容を確認できます。")
            self.button.configure(state="disabled", text="観察終了")
        if self.session.records:
            self.save.configure(state="normal")
        self.log.configure(state="disabled")

    def step(self):
        if self.busy or self.session.attempts >= LIMIT:
            return
        self.tabs.select(1)
        if not self.live:
            return
        self.busy = True
        self.button.configure(state="disabled")
        try:
            offer, amount = gateway.reflection_offer()
            if not messagebox.askyesno("今回の送信を確認", describe(offer, amount, self.data),
                                       default="no", parent=self.root):
                self.busy = False
                self.button.configure(state="normal")
                return
            self.turn = self.session.begin(self.data)
        except (SafetyError, OSError, ValueError, TypeError, KeyError) as exc:
            return self.stop(str(exc) if isinstance(exc, SafetyError) else "configuration")
        self.status.configure(text="入力計測・生成・精算中　｜　確定前のゲーム時刻を表示しています")
        Thread(target=self.worker, args=(self.turn, offer), daemon=False).start()
        self.root.after(75, self.poll)

    def worker(self, turn, offer):
        # Worker never touches Tk. The gateway settles the reservation before returning.
        self.done.put(gateway.run_reflection(self.session, turn, offer))

    def stop(self, why):
        self.busy = False
        self.session.close()
        self.status.configure(text=f"停止　{why}　｜　今回の認識・時刻は未反映。再送せず台帳を確認してください。")
        self.button.configure(state="disabled", text="観察停止")

    def poll(self):
        try:
            result = self.done.get_nowait()
        except Empty:
            self.root.after(75, self.poll)
            return
        if result.status != "success":
            return self.stop(result.reason or result.status)
        try:
            item = self.session.finish(self.turn, result)
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
            return self.stop("応答は精算済み・形式または参照が無効")
        self.busy = False
        n = len(self.session.records)
        self.status.configure(text=f"OpenAI  /  gpt-6.1-terra　{n}回目の判断を記録しました。"
                              "終了前に必要な記録を書き出せます。")
        raw = json.loads(self.turn.prompt)
        self.sent.configure(state="normal")
        if n == 1:
            self.sent.delete("1.0", "end")
        self.sent.insert("1.0", f"第{n}回　指示と入力\n" + packet_text(json.loads(raw["input"])) + "\n\n")
        self.sent.configure(state="disabled")
        self.sent.yview_moveto(0)
        self.tabs.select(2)
        self.log.configure(state="normal")
        if n == 1:
            self.log.delete("1.0", "end")
        self.log.insert("end", f"第{n}回　{minutes_to_clock(item['at'])}　", "rc")
        background = {"wait": "待機 5分", "observe": "観察 3分", None: "行動なし"}
        self.log.insert("end", f"愉快犯　{background[item['background']]}\n", "rc")
        self.log.insert("end", item["review"] + "\n")
        histories = get_subjective_history(self.session.world, ACTOR)
        refs = {r["revision_id"]: r["sequence"] for b in histories.values() for r in b["revisions"]}
        if item["reviewed"]:
            self.log.insert("end", "参照した版　" + "・".join(f"#{refs[r]}" for r in item["reviewed"]) + "\n", "gold")
        if not item["changes"]:
            self.log.insert("end", "認識に変化なし。\n", "gold")
        for change in item["changes"]:
            row = histories[change["belief_id"]]["revisions"][-1]
            self.log.insert("end", f"#{row['sequence']}　{row['proposition']}\n", "gold")
            self.log.insert("end", row["reason"] + "\n")
        self.log.insert("end", "\n")
        self.log.see("end")
        self.button.configure(state="normal")
        self.refresh()

    def export(self):
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".json",
                                             initialfile="RC-3d-2.json", initialdir=str(Path.home()))
        if path:
            try:
                with open(path, "x", encoding="utf-8") as stream:
                    stream.write(report(self.session))
            except OSError:
                messagebox.showerror("書き出し失敗", "新しいファイル名と保存先を指定してください。", parent=self.root)
            else:
                self.status.configure(text="判断と理由、認識の履歴を書き出しました。")

    def close(self):
        if self.busy:
            self.status.configure(text="精算が終わるまでお待ちください。")
            return
        self.session.close()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.live:
        try:
            gateway.reflection_offer()
        except Exception as exc:
            reason = str(exc) if isinstance(exc, SafetyError) else "configuration_or_ledger"
            raise SystemExit(f"送信前に停止 ｜ {reason}　docs/RC_REFLECTION.md を確認してください。")
        if not os.environ.get("GM_AI_OPENAI_PROJECT"):
            os.environ["GM_AI_OPENAI_PROJECT"] = input("GM-AI専用プロジェクトID（手元のみ） > ").strip()
        if not os.environ.get("GM_AI_OPENAI_API_KEY"):
            if not sys.stdin.isatty():
                raise SystemExit("非表示入力ができる端末で実行してください。")
            os.environ["GM_AI_OPENAI_API_KEY"] = getpass.getpass("GM-AI専用キー（非表示） > ").strip()
    root = tk.Tk()
    app = Observer(root, live=args.live)
    root.mainloop()


if __name__ == "__main__":
    main()
