import json
import socket
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

# DVL A50 預設設定
DVL_IP = "192.168.2.95"
DVL_PORT = 16171
DURATION = 10  # 執行 10 秒後自動關閉


class DVLRawViewer:

    def __init__(self, root):
        self.root = root
        self.root.title("DVL A50 原始訊號即時監控 (10秒自動關閉)")
        self.root.geometry("800x500")

        self.setup_ui()
        # 啟動時自動開始接收
        threading.Thread(target=self.start_streaming, daemon=True).start()

    def setup_ui(self):
        # 狀態標籤
        self.lbl_status = ttk.Label(
            self.root,
            text=f"狀態: 正在建立連線至 {DVL_IP}:{DVL_PORT}...",
            font=("Arial", 11, "bold"),
            foreground="blue",
        )
        self.lbl_status.pack(anchor="w", padx=10, pady=5)

        # 倒數計時標籤
        self.lbl_timer = ttk.Label(
            self.root,
            text=f"剩餘時間: {DURATION} 秒",
            font=("Arial", 11, "bold"),
            foreground="darkred",
        )
        self.lbl_timer.pack(anchor="w", padx=10, pady=2)

        # 原始文字顯示框 (含滾動條)
        frame_text = ttk.Frame(self.root)
        frame_text.pack(fill="both", expand=True, padx=10, pady=5)

        self.txt_display = tk.Text(
            frame_text, wrap="none", font=("Consolas", 9)
        )
        scrollbar_y = ttk.Scrollbar(
            frame_text, orient="vertical", command=self.txt_display.yview
        )
        scrollbar_x = ttk.Scrollbar(
            frame_text, orient="horizontal", command=self.txt_display.xview
        )

        self.txt_display.configure(
            yscrollcommand=scrollbar_y.set, xscrollcommand=scrollbar_x.set
        )

        scrollbar_y.pack(side="right", fill="y")
        scrollbar_x.pack(side="bottom", fill="x")
        self.txt_display.pack(side="left", fill="both", expand=True)

    def append_log(self, text):
        """將字串寫入 UI 文字框並自動滾動到最下方"""
        self.txt_display.insert(tk.END, text + "\n")
        self.txt_display.see(tk.END)

    def start_streaming(self):
        client = None
        try:
            # 建立最基礎的 Socket
            client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            client.settimeout(5.0)
            client.connect((DVL_IP, DVL_PORT))

            self.root.after(
                0,
                self.lbl_status.config,
                {"text": "狀態: 🟢 連線成功！正在接收原始 JSON 串流...", "foreground": "green"},
            )

            start_time = time.time()
            buffer = ""

            while True:
                elapsed = time.time() - start_time
                remaining = int(DURATION - elapsed)

                if remaining < 0:
                    break

                # 更新倒數 UI
                self.root.after(
                    0,
                    self.lbl_timer.config,
                    {"text": f"剩餘時間: {max(0, remaining)} 秒"},
                )

                try:
                    raw_bytes = client.recv(1024)
                    if not raw_bytes:
                        break

                    buffer += raw_bytes.decode("utf-8", errors="ignore")

                    while "\n" in buffer:
                        line, buffer = buffer.split("\n", 1)
                        line = line.strip()
                        if line:
                            # 格式化 JSON 讓呈現更易讀，若解析失敗則顯示原字串
                            try:
                                pkt = json.loads(line)
                                formatted_str = json.dumps(
                                    pkt, ensure_ascii=False
                                )
                            except:
                                formatted_str = line

                            self.root.after(
                                0, self.append_log, f"[{time.strftime('%H:%M:%S')}] {formatted_str}"
                            )

                except socket.timeout:
                    continue

            # 結束並關閉 Socket
            client.close()
            self.root.after(
                0,
                self.lbl_status.config,
                {"text": "狀態: 🏁 10 秒抓取完畢，程式即將自動關閉...", "foreground=": "purple"},
            )
            time.sleep(1.0)
            self.root.after(0, self.root.destroy)

        except Exception as e:
            if client:
                try:
                    client.close()
                except:
                    pass
            self.root.after(
                0,
                self.lbl_status.config,
                {"text": f"狀態: 🔴 連線失敗: {e}", "foreground": "red"},
            )
            self.root.after(
                0,
                messagebox.showerror,
                "連線錯誤",
                f"無法連線至 {DVL_IP}:{DVL_PORT}\n錯誤訊息: {e}",
            )


if __name__ == "__main__":
    root = tk.Tk()
    app = DVLRawViewer(root)
    root.mainloop()