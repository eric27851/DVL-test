"""
DVL A50 即時監控 GUI（原始封包 + 圖表 + 10秒擷取 + 重置按鈕）

需求套件：
    pip install matplotlib

功能：
    - 建立 TCP 連線後即時抓取 JSON 封包，格式化後捲動顯示在左側文字框
    - 右側同步繪製：
        1) 速度 (vx, vy, vz) 隨時間變化的折線圖
        2) 水平位置 (x, y) 移動軌跡圖
    - 每次啟動 / 按下「重置」按鈕後，只擷取 10 秒的資料，時間到自動停止
      （視窗不會關閉，方便查看這一輪的圖表與數據，按重置可重新擷取下一輪）
"""

import socket
import json
import time
import threading
import tkinter as tk
from tkinter import ttk

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

DVL_IP = "192.168.2.95"
DVL_PORT = 16171
DURATION = 10           # 每一輪擷取的秒數
RECV_TIMEOUT = 1.0      # recv() 逾時秒數，讓迴圈能定期檢查停止旗標
CHART_REFRESH_MS = 300  # 圖表重繪頻率 (毫秒)


class DVLApp:
    def __init__(self, root):
        self.root = root
        self.root.title("DVL A50 即時監控系統 (數據 + 圖表 + 10秒擷取)")
        self.root.geometry("1150x700")

        self.session = 0                 # 每次 reset 遞增，過濾舊執行緒的過期回呼
        self.client = None
        self.worker = None
        self.stop_event = threading.Event()
        self.start_time = time.time()
        self.running = False
        self.data_lock = threading.Lock()  # 保護底下的資料緩衝區

        # 圖表資料緩衝區
        self.t_vel, self.vx, self.vy, self.vz = [], [], [], []
        self.pos_x, self.pos_y = [], []

        self.setup_ui()
        self.start_session()

    # ---------------- UI 建構 ----------------
    def setup_ui(self):
        top = ttk.Frame(self.root)
        top.pack(fill="x", padx=10, pady=(10, 4))

        self.lbl_status = ttk.Label(top, text="狀態: 準備中...",
                                     font=("Arial", 11, "bold"), foreground="blue")
        self.lbl_status.pack(side="left")

        self.lbl_timer = ttk.Label(top, text=f"剩餘時間: {DURATION} 秒",
                                    font=("Arial", 11, "bold"), foreground="darkred")
        self.lbl_timer.pack(side="left", padx=20)

        self.btn_reset = ttk.Button(top, text="重置 / 重新擷取 10 秒", command=self.on_reset)
        self.btn_reset.pack(side="right")

        body = ttk.Panedwindow(self.root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=5)

        # 左側：原始 JSON 文字
        left = ttk.Frame(body)
        body.add(left, weight=1)

        ttk.Label(left, text="原始封包 (JSON)").pack(anchor="w")
        frame_text = ttk.Frame(left)
        frame_text.pack(fill="both", expand=True)

        self.txt_display = tk.Text(frame_text, wrap="none", font=("Consolas", 9))
        scrollbar_y = ttk.Scrollbar(frame_text, orient="vertical", command=self.txt_display.yview)
        scrollbar_x = ttk.Scrollbar(frame_text, orient="horizontal", command=self.txt_display.xview)
        self.txt_display.configure(yscrollcommand=scrollbar_y.set, xscrollcommand=scrollbar_x.set)
        scrollbar_y.pack(side="right", fill="y")
        scrollbar_x.pack(side="bottom", fill="x")
        self.txt_display.pack(side="left", fill="both", expand=True)

        # 右側：圖表
        right = ttk.Frame(body)
        body.add(right, weight=1)

        self.fig = Figure(figsize=(5, 6), dpi=100)
        self.ax_vel = self.fig.add_subplot(211)
        self.ax_pos = self.fig.add_subplot(212)
        self._init_axes()

        self.canvas = FigureCanvasTkAgg(self.fig, master=right)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        self.root.after(CHART_REFRESH_MS, self.refresh_chart)

    def _init_axes(self):
        self.ax_vel.clear()
        self.ax_vel.set_title("速度 Velocity (m/s)")
        self.ax_vel.set_xlabel("時間 (s)")
        self.ax_vel.set_ylabel("m/s")
        self.ax_vel.grid(True, linewidth=0.3)

        self.ax_pos.clear()
        self.ax_pos.set_title("水平位置軌跡 Position (m)")
        self.ax_pos.set_xlabel("X (m)")
        self.ax_pos.set_ylabel("Y (m)")
        self.ax_pos.grid(True, linewidth=0.3)
        self.fig.tight_layout()

    # ---------------- 執行緒安全的 UI 更新 ----------------
    def append_log(self, session, text):
        if session != self.session:
            return  # 上一輪的過期訊息，忽略
        self.txt_display.insert(tk.END, text + "\n")
        self.txt_display.see(tk.END)

    def update_status(self, session, text, color="black"):
        if session != self.session:
            return
        self.lbl_status.config(text=text, foreground=color)

    def update_timer(self, seconds):
        self.lbl_timer.config(text=f"剩餘時間: {seconds} 秒")

    # ---------------- 圖表定期重繪 ----------------
    def refresh_chart(self):
        with self.data_lock:
            t_vel = list(self.t_vel)
            vx = list(self.vx)
            vy = list(self.vy)
            vz = list(self.vz)
            pos_x = list(self.pos_x)
            pos_y = list(self.pos_y)

        self.ax_vel.clear()
        self.ax_vel.set_title("速度 Velocity (m/s)")
        self.ax_vel.set_xlabel("時間 (s)")
        self.ax_vel.set_ylabel("m/s")
        self.ax_vel.grid(True, linewidth=0.3)
        if t_vel:
            self.ax_vel.plot(t_vel, vx, label="vx")
            self.ax_vel.plot(t_vel, vy, label="vy")
            self.ax_vel.plot(t_vel, vz, label="vz")
            self.ax_vel.legend(loc="upper right", fontsize=8)

        self.ax_pos.clear()
        self.ax_pos.set_title("水平位置軌跡 Position (m)")
        self.ax_pos.set_xlabel("X (m)")
        self.ax_pos.set_ylabel("Y (m)")
        self.ax_pos.grid(True, linewidth=0.3)
        if pos_x:
            self.ax_pos.plot(pos_x, pos_y, marker="o", markersize=2, linewidth=1)
            self.ax_pos.plot(pos_x[-1], pos_y[-1], "ro")  # 最新位置標紅點

        self.fig.tight_layout()
        self.canvas.draw_idle()
        self.root.after(CHART_REFRESH_MS, self.refresh_chart)

    # ---------------- 一輪 10 秒擷取的生命週期 ----------------
    def start_session(self):
        """開始（或由 reset 重新開始）一輪 10 秒的資料擷取"""
        self.session += 1
        session = self.session

        with self.data_lock:
            self.t_vel, self.vx, self.vy, self.vz = [], [], [], []
            self.pos_x, self.pos_y = [], []

        self.txt_display.delete("1.0", tk.END)
        self._init_axes()
        self.canvas.draw_idle()

        self.stop_event = threading.Event()
        self.start_time = time.time()
        self.running = True
        self.client = None
        self.btn_reset.config(state="disabled", text="擷取中...")

        self.update_status(session, f"狀態: 正在連線至 DVL A50 ({DVL_IP}:{DVL_PORT})...", "blue")
        self.update_timer(DURATION)

        self.worker = threading.Thread(target=self.start_dvl_stream, args=(session,), daemon=True)
        self.worker.start()

        self.root.after(200, lambda: self.tick(session))

    def tick(self, session):
        if session != self.session:
            return  # 已經被 reset 蓋過，這條計時鏈結束
        elapsed = time.time() - self.start_time
        remaining = max(0, int(DURATION - elapsed + 0.999))
        self.update_timer(remaining)

        if elapsed >= DURATION:
            self.finish_session(session)
            return

        self.root.after(200, lambda: self.tick(session))

    def finish_session(self, session):
        if session != self.session or not self.running:
            return
        self.running = False
        self.update_status(session, "本輪 10 秒擷取完成，可按右上角按鈕重置並重新擷取。", "purple")
        self.stop_event.set()

        if self.client is not None:
            try:
                self.client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.client.close()
            except OSError:
                pass

        self.btn_reset.config(state="normal", text="重置 / 重新擷取 10 秒")

    def on_reset(self):
        if self.running:
            self.finish_session(self.session)  # 若還在跑，先強制收尾
        self.start_session()

    # ---------------- 背景執行緒：socket 收資料 ----------------
    def start_dvl_stream(self, session):
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.settimeout(5.0)
        self.client = client
        stop_event = self.stop_event

        try:
            client.connect((DVL_IP, DVL_PORT))
            client.settimeout(RECV_TIMEOUT)  # 短逾時，而非 None，才能定期檢查 stop_event

            self.root.after(0, self.update_status, session, "連線成功！開始接收數據...", "green")

            buffer = ""

            while not stop_event.is_set():
                try:
                    raw_data = client.recv(4096)
                except socket.timeout:
                    continue  # 這一秒沒收到資料也沒關係，回頭檢查是否該停止
                except OSError:
                    break  # socket 已被主執行緒關閉

                if not raw_data:
                    self.root.after(0, self.append_log, session, "連線已由 DVL 端中斷")
                    break

                buffer += raw_data.decode('utf-8', errors='ignore')

                while '\n' in buffer:
                    line, buffer = buffer.split('\n', 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        pkt = json.loads(line)
                    except json.JSONDecodeError:
                        self.root.after(0, self.append_log, session, f"[JSON 解析錯誤] 原始字串: {line}")
                        continue

                    header = (
                        "=" * 60
                        + f"\n【封包】type: {pkt.get('type', 'N/A')} | format: {pkt.get('format', 'N/A')}\n"
                        + "-" * 60
                    )
                    pretty_json = json.dumps(pkt, indent=2, ensure_ascii=False)
                    full_log = f"{header}\n{pretty_json}\n{'=' * 60}\n"
                    self.root.after(0, self.append_log, session, full_log)

                    self.record_data_point(pkt)

        except socket.timeout:
            self.root.after(0, self.update_status, session, f"連線失敗：無法連上 {DVL_IP}:{DVL_PORT}", "red")
        except Exception as e:
            self.root.after(0, self.update_status, session, f"發生錯誤: {e}", "red")
        finally:
            try:
                client.close()
            except OSError:
                pass
            self.root.after(0, self.append_log, session, "Socket 已關閉。")

    def record_data_point(self, pkt):
        """依封包類型把數值存進圖表資料緩衝區。
        DVL A50 常見的兩種封包：
            type == "velocity"      -> 含 vx, vy, vz, altitude 等
            type == "position_local"-> 含 x, y, z 等（航位推算位置）
        """
        t = time.time() - self.start_time
        ptype = pkt.get("type")

        with self.data_lock:
            if ptype == "velocity" and all(k in pkt for k in ("vx", "vy", "vz")):
                self.t_vel.append(t)
                self.vx.append(pkt["vx"])
                self.vy.append(pkt["vy"])
                self.vz.append(pkt["vz"])

            elif ptype == "position_local" and all(k in pkt for k in ("x", "y")):
                self.pos_x.append(pkt["x"])
                self.pos_y.append(pkt["y"])


if __name__ == '__main__':
    root = tk.Tk()
    app = DVLApp(root)
    root.mainloop()