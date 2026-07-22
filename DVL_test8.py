"""
DVL A50 即時監控儀表板 (深色美化版)

需求套件：
    pip install matplotlib

功能：
    - 按下「開始擷取 15 秒」才會連線並開始收資料，時間到自動停止、
      自動把這 15 秒收到的所有封包匯出成 CSV
    - 「重置畫面」是完全獨立的按鈕：只負責停止目前連線（如果還在跑）、
      清空文字紀錄與圖表、把狀態拉回初始畫面；不會自動開始下一輪擷取
    - 右側同步繪製兩張即時圖表：
        1) 速度 (vx, vy, vz) 隨時間變化的折線圖
        2) 水平位置 (x, y) 移動軌跡圖
    - 左側封包紀錄改成「一個封包一行」的精簡格式，數值固定小數位對齊，
      不再整包印出巢狀 JSON，畫面更好閱讀（完整原始欄位仍會存進 CSV）
"""

import socket
import json
import csv
import os
import time
import threading
import tkinter as tk
from tkinter import ttk

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

# ---------------- 基本設定 ----------------
DVL_IP = "192.168.194.95"
DVL_PORT = 16171
DURATION = 15            # 每一輪擷取的秒數
RECV_TIMEOUT = 1.0       # recv() 逾時秒數，讓迴圈能定期檢查停止旗標
CHART_REFRESH_MS = 300   # 圖表重繪頻率 (毫秒)
CAPTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dvl_captures")

# ---------------- 配色（深色儀表板風格） ----------------
BG = "#151a23"
PANEL = "#1e2530"
PANEL_ALT = "#11151d"
ACCENT = "#00d4b1"
ACCENT_DIM = "#0a9e85"
TEXT = "#e7ebf1"
MUTED = "#7d8798"
RED = "#ff5c6c"
ORANGE = "#ffb454"
CYAN = "#4fd1ff"
FONT_UI = ("Segoe UI", 10)
FONT_HEADER = ("Segoe UI", 16, "bold")
FONT_TIMER = ("Segoe UI", 22, "bold")
FONT_MONO = ("Consolas", 10)


class DVLApp:
    def __init__(self, root):
        self.root = root
        self.root.title("DVL A50 即時監控儀表板")
        self.root.geometry("1250x760")
        self.root.configure(bg=BG)

        self.session = 0                   # 每次開始/重置遞增，過濾過期的背景回呼
        self.client = None
        self.worker = None
        self.stop_event = threading.Event()
        self.start_time = time.time()
        self.running = False
        self.data_lock = threading.Lock()  # 保護底下所有資料緩衝區

        # 圖表資料緩衝區
        self.t_vel, self.vx, self.vy, self.vz = [], [], [], []
        self.pos_x, self.pos_y = [], []
        # 完整封包紀錄（用來匯出 CSV）
        self.records = []
        self.packet_count = 0

        self._build_style()
        self.setup_ui()
        self.init_idle_state()   # 開機時只顯示待機畫面，不自動連線

    # ==================== 樣式 ====================
    def _build_style(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=PANEL)
        style.configure("TPanedwindow", background=BG)

        style.configure("TLabel", background=BG, foreground=TEXT, font=FONT_UI)
        style.configure("Card.TLabel", background=PANEL, foreground=TEXT, font=FONT_UI)
        style.configure("Header.TLabel", background=BG, foreground=TEXT, font=FONT_HEADER)
        style.configure("Sub.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Timer.TLabel", background=BG, foreground=ACCENT, font=FONT_TIMER)
        style.configure("Count.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))

        style.configure("TLabelframe", background=PANEL, foreground=TEXT, borderwidth=0)
        style.configure("TLabelframe.Label", background=PANEL, foreground=ACCENT,
                         font=("Segoe UI", 10, "bold"))

        style.configure("Accent.TButton", background=ACCENT, foreground="#0b0f14",
                         font=("Segoe UI", 10, "bold"), padding=(14, 8), borderwidth=0)
        style.map("Accent.TButton",
                  background=[("active", ACCENT_DIM), ("disabled", "#3a4250")],
                  foreground=[("disabled", "#7d8798")])

        style.configure("Secondary.TButton", background=PANEL, foreground=TEXT,
                         font=("Segoe UI", 10, "bold"), padding=(14, 8), borderwidth=1)
        style.map("Secondary.TButton", background=[("active", "#2a3241")])

        style.configure("Vertical.TScrollbar", background=PANEL, troughcolor=BG,
                         bordercolor=BG, arrowcolor=MUTED)
        style.configure("Horizontal.TScrollbar", background=PANEL, troughcolor=BG,
                         bordercolor=BG, arrowcolor=MUTED)

    # ==================== UI 建構 ====================
    def setup_ui(self):
        # ---- 頂部標題列 ----
        header = ttk.Frame(self.root, style="TFrame")
        header.pack(fill="x", padx=18, pady=(16, 6))

        title_box = ttk.Frame(header, style="TFrame")
        title_box.pack(side="left")
        ttk.Label(title_box, text="DVL A50 即時監控儀表板", style="Header.TLabel").pack(anchor="w")
        ttk.Label(title_box, text=f"{DVL_IP} : {DVL_PORT}", style="Sub.TLabel").pack(anchor="w")

        timer_box = ttk.Frame(header, style="TFrame")
        timer_box.pack(side="right")
        self.lbl_timer = ttk.Label(timer_box, text=f"{DURATION}s", style="Timer.TLabel")
        self.lbl_timer.pack(anchor="e")
        ttk.Label(timer_box, text="本輪剩餘時間", style="Sub.TLabel").pack(anchor="e")

        # ---- 狀態列 ----
        status_bar = ttk.Frame(self.root, style="Card.TFrame")
        status_bar.pack(fill="x", padx=18, pady=(0, 10))

        self.lbl_status = ttk.Label(status_bar, text="狀態: 準備中...", style="Card.TLabel",
                                     font=("Segoe UI", 10, "bold"))
        self.lbl_status.pack(side="left", padx=14, pady=10)

        self.lbl_count = ttk.Label(status_bar, text="已收到封包: 0", style="Count.TLabel")
        self.lbl_count.pack(side="left", padx=6)

        # 兩個獨立按鈕：開始擷取 / 重置畫面，各自對應獨立的函式，互不呼叫對方
        self.btn_reset = ttk.Button(status_bar, text="重置畫面",
                                     style="Secondary.TButton", command=self.reset_view)
        self.btn_reset.pack(side="right", padx=(0, 14), pady=8)

        self.btn_start = ttk.Button(status_bar, text="開始擷取 15 秒",
                                     style="Accent.TButton", command=self.start_capture)
        self.btn_start.pack(side="right", padx=6, pady=8)

        # ---- 主體：左右兩欄 ----
        body = ttk.Panedwindow(self.root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=18, pady=(0, 16))

        # 左側：原始封包（精簡排版）
        left = ttk.Labelframe(body, text="  封包紀錄（精簡格式）  ", padding=8)
        body.add(left, weight=1)

        frame_text = tk.Frame(left, bg=PANEL)
        frame_text.pack(fill="both", expand=True)

        self.txt_display = tk.Text(
            frame_text, wrap="none", font=FONT_MONO,
            bg=PANEL_ALT, fg=TEXT, insertbackground=ACCENT,
            borderwidth=0, highlightthickness=0, padx=10, pady=8
        )
        scrollbar_y = ttk.Scrollbar(frame_text, orient="vertical", command=self.txt_display.yview)
        scrollbar_x = ttk.Scrollbar(frame_text, orient="horizontal", command=self.txt_display.xview)
        self.txt_display.configure(yscrollcommand=scrollbar_y.set, xscrollcommand=scrollbar_x.set)
        scrollbar_y.pack(side="right", fill="y")
        scrollbar_x.pack(side="bottom", fill="x")
        self.txt_display.pack(side="left", fill="both", expand=True)

        # 依訊息類型上色，方便掃視
        self.txt_display.tag_configure("info", foreground=MUTED)
        self.txt_display.tag_configure("vel", foreground=CYAN)
        self.txt_display.tag_configure("pos", foreground=ACCENT)
        self.txt_display.tag_configure("other", foreground=ORANGE)
        self.txt_display.tag_configure("err", foreground=RED)

        # 右側：圖表
        right = ttk.Labelframe(body, text="  即時圖表  ", padding=8)
        body.add(right, weight=1)

        self.fig = Figure(figsize=(5, 6), dpi=100)
        self.fig.patch.set_facecolor(PANEL)
        self.ax_vel = self.fig.add_subplot(211)
        self.ax_pos = self.fig.add_subplot(212)
        self._init_axes()

        self.canvas = FigureCanvasTkAgg(self.fig, master=right)
        self.canvas.get_tk_widget().configure(bg=PANEL, highlightthickness=0)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        self.root.after(CHART_REFRESH_MS, self.refresh_chart)

    def _style_axis(self, ax, title, xlabel, ylabel):
        ax.clear()
        ax.set_facecolor(PANEL)
        ax.set_title(title, color=TEXT, fontsize=10, fontweight="bold")
        ax.set_xlabel(xlabel, color=MUTED, fontsize=8)
        ax.set_ylabel(ylabel, color=MUTED, fontsize=8)
        ax.tick_params(colors=MUTED, labelsize=8)
        for spine in ax.spines.values():
            spine.set_color(MUTED)
            spine.set_alpha(0.3)
        ax.grid(True, linewidth=0.4, color=MUTED, alpha=0.25)

    def _init_axes(self):
        self._style_axis(self.ax_vel, "速度 Velocity", "時間 (s)", "m/s")
        self._style_axis(self.ax_pos, "水平位置軌跡 Position", "X (m)", "Y (m)")
        self.fig.tight_layout()

    # ==================== 執行緒安全的 UI 更新 ====================
    def append_log(self, session, text, tag=None):
        if session != self.session:
            return
        if tag:
            self.txt_display.insert(tk.END, text + "\n", tag)
        else:
            self.txt_display.insert(tk.END, text + "\n")
        self.txt_display.see(tk.END)

    def update_status(self, session, text, color=TEXT):
        if session != self.session:
            return
        self.lbl_status.config(text=text, foreground=color)

    def update_timer(self, seconds):
        self.lbl_timer.config(text=f"{seconds}s")

    def update_count(self, session):
        if session != self.session:
            return
        self.lbl_count.config(text=f"已收到封包: {self.packet_count}")

    # ==================== 圖表定期重繪 ====================
    def refresh_chart(self):
        with self.data_lock:
            t_vel = list(self.t_vel)
            vx, vy, vz = list(self.vx), list(self.vy), list(self.vz)
            pos_x, pos_y = list(self.pos_x), list(self.pos_y)

        self._style_axis(self.ax_vel, "速度 Velocity", "時間 (s)", "m/s")
        if t_vel:
            self.ax_vel.plot(t_vel, vx, label="vx", color=CYAN, linewidth=1.6)
            self.ax_vel.plot(t_vel, vy, label="vy", color=ACCENT, linewidth=1.6)
            self.ax_vel.plot(t_vel, vz, label="vz", color=ORANGE, linewidth=1.6)
            self.ax_vel.legend(loc="upper right", fontsize=8, facecolor=PANEL,
                                edgecolor=MUTED, labelcolor=TEXT)

        self._style_axis(self.ax_pos, "水平位置軌跡 Position", "X (m)", "Y (m)")
        if pos_x:
            self.ax_pos.plot(pos_x, pos_y, marker="o", markersize=2, linewidth=1.2, color=CYAN)
            self.ax_pos.plot(pos_x[-1], pos_y[-1], "o", color=RED, markersize=6)

        self.fig.tight_layout()
        self.canvas.draw_idle()
        self.root.after(CHART_REFRESH_MS, self.refresh_chart)

    # ==================== 待機畫面（開機時呼叫一次） ====================
    def init_idle_state(self):
        self.session += 1
        session = self.session
        self.running = False
        self.txt_display.delete("1.0", tk.END)
        self._init_axes()
        self.canvas.draw_idle()
        self.update_timer(DURATION)
        self.update_status(session, "尚未開始擷取，請按下「開始擷取 15 秒」。", MUTED)
        self.update_count(session)
        self.btn_start.config(state="normal", text="開始擷取 15 秒")

    # ==================== 功能一：開始擷取 15 秒（獨立函式） ====================
    def start_capture(self):
        """只負責『開始一輪 15 秒擷取』，不做任何清空以外的重置邏輯"""
        if self.running:
            return  # 已經在跑了，避免重複啟動

        self.session += 1
        session = self.session

        with self.data_lock:
            self.t_vel, self.vx, self.vy, self.vz = [], [], [], []
            self.pos_x, self.pos_y = [], []
            self.records = []
        self.packet_count = 0

        self.txt_display.delete("1.0", tk.END)
        self._init_axes()
        self.canvas.draw_idle()

        self.stop_event = threading.Event()
        self.start_time = time.time()
        self.running = True
        self.client = None
        self.btn_start.config(state="disabled", text="擷取中...")

        self.update_status(session, f"狀態: 正在連線至 DVL A50 ({DVL_IP}:{DVL_PORT})...", CYAN)
        self.update_timer(DURATION)
        self.update_count(session)

        self.worker = threading.Thread(target=self.start_dvl_stream, args=(session,), daemon=True)
        self.worker.start()

        self.root.after(200, lambda: self.tick(session))

    def tick(self, session):
        if session != self.session:
            return
        elapsed = time.time() - self.start_time
        remaining = max(0, int(DURATION - elapsed + 0.999))
        self.update_timer(remaining)

        if elapsed >= DURATION:
            self.finish_capture(session)
            return

        self.root.after(200, lambda: self.tick(session))

    def finish_capture(self, session):
        """15 秒時間到，正常結束擷取並自動匯出 CSV（由 tick 呼叫，不是重置）"""
        if session != self.session or not self.running:
            return
        self.running = False
        self.stop_event.set()
        self._close_client()

        with self.data_lock:
            records_copy = list(self.records)

        filename = self.export_csv(records_copy)
        if filename:
            self.update_status(session, f"擷取完成，已匯出 CSV：{filename}", ACCENT)
            self.append_log(session, f"[CSV 已匯出] {filename}", "info")
        else:
            self.update_status(session, "擷取完成，但本輪沒有收到任何資料。", ORANGE)

        self.btn_start.config(state="normal", text="開始擷取 15 秒")

    # ==================== 功能二：重置畫面（獨立函式，不會自動重新擷取） ====================
    def reset_view(self):
        """只負責『停止目前擷取（如果有）+ 清空畫面』，完全獨立於開始擷取的邏輯，
        使用者要重新收資料時，需另外按下「開始擷取 15 秒」"""
        session = self.session + 1
        self.session = session

        if self.running:
            self.running = False
            self.stop_event.set()
            self._close_client()

        with self.data_lock:
            self.t_vel, self.vx, self.vy, self.vz = [], [], [], []
            self.pos_x, self.pos_y = [], []
            self.records = []
        self.packet_count = 0

        self.txt_display.delete("1.0", tk.END)
        self._init_axes()
        self.canvas.draw_idle()
        self.update_timer(DURATION)
        self.update_count(session)
        self.update_status(session, "已重置，請按下「開始擷取 15 秒」進行下一輪。", MUTED)
        self.btn_start.config(state="normal", text="開始擷取 15 秒")

    def _close_client(self):
        if self.client is not None:
            try:
                self.client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.client.close()
            except OSError:
                pass

    # ==================== CSV 匯出 ====================
    def export_csv(self, records):
        if not records:
            return None

        fieldnames = ["elapsed_s"]
        seen = set(fieldnames)
        for r in records:
            for k in r.keys():
                if k not in seen:
                    seen.add(k)
                    fieldnames.append(k)

        os.makedirs(CAPTURE_DIR, exist_ok=True)
        filename = os.path.join(
            CAPTURE_DIR, f"dvl_capture_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        )

        with open(filename, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in records:
                row = {}
                for k in fieldnames:
                    v = r.get(k, "")
                    if isinstance(v, (list, dict)):
                        v = json.dumps(v, ensure_ascii=False)
                    row[k] = v
                writer.writerow(row)

        return filename

    # ==================== 精簡封包排版 ====================
    def format_packet_line(self, elapsed, pkt):
        """把封包整理成『一行、固定小數位、欄位對齊』的精簡格式，
        取代原本整包印出的巢狀 JSON，避免長陣列（如 covariance）造成畫面雜亂。"""
        ptype = pkt.get("type", "unknown")
        ts = f"[{elapsed:6.2f}s]"

        def fmt(key, width=7, prec=3):
            return f"{key}={pkt[key]:+{width}.{prec}f}" if key in pkt else None

        if ptype == "velocity":
            parts = [p for p in (fmt("vx"), fmt("vy"), fmt("vz")) if p]
            if "altitude" in pkt:
                parts.append(f"alt={pkt['altitude']:6.2f}")
            if "fom" in pkt:
                parts.append(f"fom={pkt['fom']:.3f}")
            if "valid" in pkt:
                parts.append(f"valid={pkt['valid']}")
            return f"{ts} VEL  " + "  ".join(parts), "vel"

        if ptype == "position_local":
            parts = [p for p in (fmt("x"), fmt("y"), fmt("z")) if p]
            if "std" in pkt:
                parts.append(f"std={pkt['std']:.3f}")
            return f"{ts} POS  " + "  ".join(parts), "pos"

        # 其他未知類型：只列出前幾個純量欄位，略過陣列/巢狀物件，避免亂碼感
        scalar_items = []
        for k, v in pkt.items():
            if k in ("type", "format"):
                continue
            if isinstance(v, bool):
                scalar_items.append(f"{k}={v}")
            elif isinstance(v, float):
                scalar_items.append(f"{k}={v:.3f}")
            elif isinstance(v, int):
                scalar_items.append(f"{k}={v}")
            elif isinstance(v, str):
                scalar_items.append(f"{k}={v}")
            if len(scalar_items) >= 6:
                break
        summary = "  ".join(scalar_items) if scalar_items else "(無純量欄位)"
        return f"{ts} {ptype.upper():<5} {summary}", "other"

    # ==================== 背景執行緒：socket 收資料 ====================
    def start_dvl_stream(self, session):
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.settimeout(5.0)
        self.client = client
        stop_event = self.stop_event

        try:
            client.connect((DVL_IP, DVL_PORT))
            client.settimeout(RECV_TIMEOUT)  # 短逾時，而非 None，才能定期檢查 stop_event

            self.root.after(0, self.update_status, session, "連線成功！開始接收數據...", ACCENT)

            buffer = ""

            while not stop_event.is_set():
                try:
                    raw_data = client.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break

                if not raw_data:
                    self.root.after(0, self.append_log, session, "連線已由 DVL 端中斷", "err")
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
                        self.root.after(0, self.append_log, session,
                                         f"[JSON 解析錯誤] {line[:80]}", "err")
                        continue

                    t = time.time() - self.start_time
                    line_text, tag = self.format_packet_line(t, pkt)
                    self.root.after(0, self.append_log, session, line_text, tag)
                    self.record_packet(session, pkt, t)

        except socket.timeout:
            self.root.after(0, self.update_status, session,
                             f"連線失敗：無法連上 {DVL_IP}:{DVL_PORT}", RED)
        except Exception as e:
            self.root.after(0, self.update_status, session, f"發生錯誤: {e}", RED)
        finally:
            try:
                client.close()
            except OSError:
                pass
            self.root.after(0, self.append_log, session, "Socket 已關閉。", "info")

    def record_packet(self, session, pkt, t):
        """把封包存進：1) CSV 用的完整紀錄  2) 圖表用的數值緩衝區"""
        record = {"elapsed_s": round(t, 3)}
        record.update(pkt)

        ptype = pkt.get("type")

        with self.data_lock:
            self.records.append(record)
            if ptype == "velocity" and all(k in pkt for k in ("vx", "vy", "vz")):
                self.t_vel.append(t)
                self.vx.append(pkt["vx"])
                self.vy.append(pkt["vy"])
                self.vz.append(pkt["vz"])
            elif ptype == "position_local" and all(k in pkt for k in ("x", "y")):
                self.pos_x.append(pkt["x"])
                self.pos_y.append(pkt["y"])

        self.packet_count += 1
        self.root.after(0, self.update_count, session)


if __name__ == '__main__':
    root = tk.Tk()
    app = DVLApp(root)
    root.mainloop()