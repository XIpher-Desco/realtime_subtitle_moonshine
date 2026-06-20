import tkinter as tk
import sys
import os
import queue
from moonshine_voice import MicTranscriber, TranscriptEventListener, ModelArch

# --- 設定項目 ---
# Moonshine日本語モデルのパス
# プロジェクト破棄時にモデルデータも一緒に削除できるよう、ローカルの models ディレクトリを相対参照します。
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(BASE_DIR, "models", "download.moonshine.ai", "model", "base-ja", "quantized", "base-ja")

# VAD (音声活動検知) 設定
# 文末の切れを防ぐために感度を調整できます。
# vad_threshold: 小さくするほど音声を検知し続けやすくなり、文末が切れにくくなります (デフォルト: 約0.5)
VAD_THRESHOLD = "0.25"
# vad_look_behind_sample_count: 音声開始検知時の遡りバッファサイズ (16000 = 1秒)
VAD_LOOK_BEHIND_SAMPLE_COUNT = "16000"

# 表示設定
FONT_SIZE = 28  # 現在の文字のサイズ
HISTORY_FONT_SIZE = 18  # 履歴の文字のサイズ
HISTORY_MAX_COUNT = 5  # 履歴として残す最大数
FONT_COLOR = "white"  # 文字の色
OUTLINE_COLOR = "blue"  # 縁取りの色
OUTLINE_WIDTH = 3  # 縁取りの太さ
HISTORY_OUTLINE_WIDTH = 2  # 履歴の縁取りの太さ
BACKGROUND_COLOR = "#00ff00"  # 背景色 (グリーンバック)
WINDOW_TITLE = "Real-time Transcription (Moonshine)" # ウィンドウのタイトル
INITIAL_WINDOW_SIZE = "1200x800" # ウィンドウの初期サイズ
TEXT_PADDING = 20 # テキストの左右の余白
MAIN_HISTORY_MARGIN = 120 # メインテキストと履歴の間の余白
WRAP_RIGHT_MARGIN = 800 # 右側の余白を増やして折り返しを早くする
HISTORY_ITEM_MARGIN = 30 # 履歴間の余白


class GUIListener(TranscriptEventListener):
    """Moonshineの音声認識イベントを受け取るリスナー"""
    def __init__(self, event_queue):
        self.event_queue = event_queue

    def on_line_started(self, event):
        self.event_queue.put({'type': 'started', 'text': event.line.text, 'line_id': event.line.line_id})

    def on_line_text_changed(self, event):
        self.event_queue.put({'type': 'text_changed', 'text': event.line.text, 'line_id': event.line.line_id})

    def on_line_completed(self, event):
        self.event_queue.put({'type': 'completed', 'text': event.line.text, 'line_id': event.line.line_id})

    def on_error(self, event):
        print(f"Error in Moonshine transcriber: {event}", file=sys.stderr)


class TranscriptionApp:
    def __init__(self, root):
        self.root = root
        self.root.title(WINDOW_TITLE)
        self.root.geometry(INITIAL_WINDOW_SIZE)
        self.root.configure(bg=BACKGROUND_COLOR)

        self.canvas = tk.Canvas(root, bg=BACKGROUND_COLOR, highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)

        self.display_text = ""
        self.history = []
        self.active_line_id = None
        self.is_final_text = False

        # ワーカースレッドと結果をやり取りするためのキュー
        self.queue = queue.Queue()

        self.init_moonshine()

        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.root.bind("<Configure>", self.redraw_text)
        
        # キーバインドの設定 (Rキーでクリア)
        self.root.bind("<Key-r>", self.clear_text)
        self.root.bind("<Key-R>", self.clear_text)
        
        # 音声認識を開始
        if self.transcriber:
            self.transcriber.start()
            print("マイク入力及び音声認識を開始しました。")

        self.process_queue()

    def init_moonshine(self):
        """Moonshineモデルとマイク入力を初期化する"""
        if not os.path.exists(MODEL_PATH):
            print(f"エラー: Moonshineモデルが見つかりません。パスを確認してください: {MODEL_PATH}")
            self.update_canvas_message(f"モデルが見つかりません:\n{MODEL_PATH}")
            self.transcriber = None
            return

        print("Moonshineモデルを読み込んでいます...")
        try:
            options = {
                "vad_threshold": VAD_THRESHOLD,
                "vad_look_behind_sample_count": VAD_LOOK_BEHIND_SAMPLE_COUNT
            }
            self.transcriber = MicTranscriber(
                model_path=MODEL_PATH,
                model_arch=ModelArch.BASE,
                samplerate=16000,
                options=options
            )
            self.listener = GUIListener(self.queue)
            self.transcriber.add_listener(self.listener)
            print("モデルの読み込み完了。")
        except Exception as e:
            err_msg = f"Moonshineの初期化に失敗しました:\n{e}"
            print(err_msg, file=sys.stderr)
            self.update_canvas_message(err_msg)
            self.transcriber = None

    def update_canvas_message(self, message):
        """エラーメッセージなどをCanvasに表示する"""
        self.canvas.delete("all")
        self.canvas.create_text(
            50, 50, text=message, font=(None, 16, "bold"), fill="red", anchor=tk.NW
        )

    def process_queue(self):
        """キューから認識結果を取得してGUIを更新する"""
        updated = False
        try:
            while not self.queue.empty():
                result = self.queue.get_nowait()
                updated = True
                res_type = result['type']
                text = result['text']
                line_id = result['line_id']

                if res_type == 'text_changed' or res_type == 'started':
                    if line_id != self.active_line_id:
                        # 新しい発話行が始まった場合、直前の確定テキストを履歴に移動する
                        if self.is_final_text and self.display_text.strip():
                            self.history.append(self.display_text)
                            if len(self.history) > HISTORY_MAX_COUNT:
                                self.history.pop(0)
                            self.is_final_text = False
                        self.active_line_id = line_id

                    sys.stdout.write(f"\r暫定結果: {text}")
                    sys.stdout.flush()
                    self.display_text = text
                elif res_type == 'completed':
                    print(f"\n確定結果: {text}")
                    self.display_text = text
                    self.is_final_text = True

            if updated:
                self.redraw_text()
        finally:
            self.root.after(50, self.process_queue)

    def clear_text(self, event=None):
        """現在の字幕と履歴をクリアする"""
        print("\n字幕と履歴をクリアしました。")
        self.display_text = ""
        self.history.clear()
        self.active_line_id = None
        self.is_final_text = False
        self.redraw_text()

    def redraw_text(self, event=None):
        """Canvasに現在のテキストと履歴を再描画する"""
        # 以前のテキストを削除
        self.canvas.delete("all")

        if not self.display_text and not self.history:
            return
        
        # 描画位置とスタイル
        x = TEXT_PADDING
        y = self.canvas.winfo_height() - TEXT_PADDING
        anchor_style = tk.SW # アンカーを左下(South-West)に設定

        # 履歴テキスト用の折り返す長さを指定
        history_wrap_length = self.canvas.winfo_width() - TEXT_PADDING - WRAP_RIGHT_MARGIN
        if history_wrap_length < 1:
            history_wrap_length = 1
            
        # メインテキスト用の折り返す長さを指定 (WRAP_RIGHT_MARGINの影響を受けない)
        main_wrap_length = self.canvas.winfo_width() - (TEXT_PADDING * 2)
        if main_wrap_length < 1:
            main_wrap_length = 1

        # 現在のテキスト(暫定結果)を描画
        if self.display_text:
            font_style = (None, FONT_SIZE, "bold")
            # 現在のテキストは少し右にインデントして目立たせる（左側に履歴をよけた表現）
            current_x = x + 20
            current_wrap_length = main_wrap_length - 20
            if current_wrap_length < 1:
                current_wrap_length = 1

            # 高さを取得するためのダミー描画
            text_id = self.canvas.create_text(
                current_x, y, text=self.display_text, font=font_style, width=current_wrap_length, state=tk.HIDDEN
            )
            bbox = self.canvas.bbox(text_id)
            self.canvas.delete(text_id)
            text_height = (bbox[3] - bbox[1]) if bbox else FONT_SIZE

            # 縁取りを描画
            for dx in range(-OUTLINE_WIDTH, OUTLINE_WIDTH + 1, OUTLINE_WIDTH):
                 for dy in range(-OUTLINE_WIDTH, OUTLINE_WIDTH + 1, OUTLINE_WIDTH):
                    if dx == 0 and dy == 0:
                        continue
                    self.canvas.create_text(
                        current_x + dx, y + dy, text=self.display_text, font=font_style, 
                        fill=OUTLINE_COLOR, anchor=anchor_style, justify=tk.LEFT, width=current_wrap_length
                    )
        
            # メインのテキストを描画
            self.canvas.create_text(
                current_x, y, text=self.display_text, font=font_style, 
                fill=FONT_COLOR, anchor=anchor_style, justify=tk.LEFT, width=current_wrap_length
            )
            
            y -= text_height + MAIN_HISTORY_MARGIN # 履歴描画のためY座標を上に移動

        # 履歴の描画 (新しいものから順に下から上へ積む)
        history_font_style = (None, HISTORY_FONT_SIZE, "normal")
        for hist_text in reversed(self.history):
            # 高さを取得するためのダミー描画
            text_id = self.canvas.create_text(
                x, y, text=hist_text, font=history_font_style, width=history_wrap_length, state=tk.HIDDEN
            )
            bbox = self.canvas.bbox(text_id)
            self.canvas.delete(text_id)
            text_height = (bbox[3] - bbox[1]) if bbox else HISTORY_FONT_SIZE

            # 縁取りを描画
            for dx in range(-HISTORY_OUTLINE_WIDTH, HISTORY_OUTLINE_WIDTH + 1, HISTORY_OUTLINE_WIDTH):
                 for dy in range(-HISTORY_OUTLINE_WIDTH, HISTORY_OUTLINE_WIDTH + 1, HISTORY_OUTLINE_WIDTH):
                    if dx == 0 and dy == 0:
                        continue
                    self.canvas.create_text(
                        x + dx, y + dy, text=hist_text, font=history_font_style, 
                        fill=OUTLINE_COLOR, anchor=anchor_style, justify=tk.LEFT, width=history_wrap_length
                    )
            
            # 履歴のテキストを描画
            self.canvas.create_text(
                x, y, text=hist_text, font=history_font_style, 
                fill=FONT_COLOR, anchor=anchor_style, justify=tk.LEFT, width=history_wrap_length
            )
            
            y -= text_height + HISTORY_ITEM_MARGIN # 次のテキストのY座標を上に移動

    def on_closing(self):
        """ウィンドウが閉じられたときにリソースを解放する"""
        print("\n終了します。")
        if hasattr(self, 'transcriber') and self.transcriber:
            try:
                self.transcriber.stop()
                self.transcriber.close()
            except Exception as e:
                print(f"エラー（クローズ処理）: {e}")
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = TranscriptionApp(root)
    root.mainloop()
