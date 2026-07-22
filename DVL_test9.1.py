"""
DVL A50 即時監控儀表板 (深色美化版 v2)

需求套件：
    pip install matplotlib

功能：
    - 按下「開始擷取 15 秒」才會連線並開始收資料，時間到自動停止、
      自動把這 15 秒收到的所有封包匯出成 CSV
    - 「重置畫面」是完全獨立的按鈕：只負責停止目前連線（如果還在跑）、
      清空文字紀錄與圖表、把狀態拉回初始畫面；不會自動開始下一輪擷取
    - 「位置歸零」是第三個獨立按鈕：只有在擷取進行中才能按。按下後會透過
      現有連線送出 DVL A50 官方指令 reset_dead_reckoning，讓機器內部的
      死推算位置歸零；不會中斷連線、不會停止收資料，畫面上的軌跡圖會
      從新的原點重新畫起（速度等其他資料不受影響，持續累積）
    - 右側同步繪製六張即時圖表：
        1) 速度 (vx, vy, vz) 隨時間變化
        2) 高度 (altitude) 與訊號品質 (FOM) 隨時間變化
        3) 水平位置 (x, y) 移動軌跡
        4) 深度 z 隨時間變化
        5) 姿態角 (roll, pitch, yaw) 隨時間變化
        6) 位置估計標準差 (std) 隨時間變化
      涵蓋 velocity / position_local 封包中的所有主要數值欄位
    - 左側封包紀錄仍是「一個封包一行」的精簡格式，數值固定小數位對齊
    - CSV 匯出時，任何巢狀 list/dict（例如 covariance 矩陣）都會被攤平
      成獨立欄位（例如 covariance_0, covariance_1 ...），並統一四捨五入
      浮點數位數，避免超長浮點數或巢狀 JSON 字串造成的顯示亂碼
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
CSV_FLOAT_PRECISION = 6  # CSV 中浮點數統一四捨五入到小數第幾位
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
PURPLE = "#b39dff"
FONT_UI = ("Segoe UI", 10)
FONT_HEADER = ("Segoe UI", 16, "bold")
FONT_TIMER = ("Segoe UI", 22, "bold")
FONT_MONO = ("Consolas", 10)


class DVLApp:
    def __init__(self, root):
        self.root = root
        self.root.title("DVL A50 即時監控儀表板")
        self.root.geometry("1350x900")
        self.root.configure(bg=BG)

        self.session = 0                   # 每次開始/重置遞增，過濾過期的背景回呼
        self.client = None
        self.worker = None
        self.stop_event = threading.Event()
        self.start_time = time.time()
        self.running = False
        self.data_lock = threading.Lock()  # 保護底下所有資料緩衝區

        # ---- 圖表資料緩衝區 ----
        # 速度
        self.t_vel, self.vx, self.vy, self.vz = [], [], [], []
        # 高度 / 訊號品質
        self.t_alt, self.altitude, self.fom = [], [], []
        # 水平軌跡
        self.pos_x, self.pos_y = [], []
        # 深度 / 姿態角 / 位置標準差（皆隨時間變化）
        self.t_pos, self.pos_z = [], []
        self.roll, self.pitch, self.yaw = [], [], []
        self.pos_std = []

        # 完整封包紀錄（已攤平，用來匯出 CSV）
        self.records = []
        self.packet_count = 0
        self.pending_zero_ack = False  # 是否正在等待 reset_dead_reckoning 的裝置端確認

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

        style.configure("Zero.TButton", background="#2a3241", foreground=PURPLE,
                         font=("Segoe UI", 10, "bold"), padding=(14, 8), borderwidth=1)
        style.map("Zero.TButton",
                  background=[("active", "#3a4356"), ("disabled", PANEL)],
                  foreground=[("disabled", MUTED)])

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

        # 三個獨立按鈕：開始擷取 / 位置歸零 / 重置畫面，各自對應獨立的函式，互不呼叫對方
        self.btn_reset = ttk.Button(status_bar, text="重置畫面",
                                     style="Secondary.TButton", command=self.reset_view)
        self.btn_reset.pack(side="right", padx=(0, 14), pady=8)

        self.btn_zero = ttk.Button(status_bar, text="位置歸零",
                                    style="Zero.TButton", command=self.zero_position,
                                    state="disabled")
        self.btn_zero.pack(side="right", padx=6, pady=8)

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
        self.txt_display.tag_configure("ack_ok", foreground=ACCENT, font=("Consolas", 10, "bold"))
        self.txt_display.tag_configure("ack_fail", foreground=RED, font=("Consolas", 10, "bold"))

        # 右側：圖表（可捲動，因為現在有六張子圖）
        right = ttk.Labelframe(body, text="  即時圖表  ", padding=8)
        body.add(right, weight=1)

        chart_container = tk.Frame(right, bg=PANEL)
        chart_container.pack(fill="both", expand=True)

        self.fig = Figure(figsize=(6.6, 12.5), dpi=100)
        self.fig.patch.set_facecolor(PANEL)
        # 4 列 x 2 欄，共 7 張子圖，涵蓋所有主要數值欄位
        self.ax_vel = self.fig.add_subplot(421)
        self.ax_alt = self.fig.add_subplot(422)
        self.ax_xy_t = self.fig.add_subplot(423)
        self.ax_pos = self.fig.add_subplot(424)
        self.ax_z = self.fig.add_subplot(425)
        self.ax_att = self.fig.add_subplot(426)
        self.ax_std = self.fig.add_subplot(427)
        self._init_axes()

        canvas_scroll = tk.Canvas(chart_container, bg=PANEL, highlightthickness=0)
        vbar = ttk.Scrollbar(chart_container, orient="vertical", command=canvas_scroll.yview)
        canvas_scroll.configure(yscrollcommand=vbar.set)
        vbar.pack(side="right", fill="y")
        canvas_scroll.pack(side="left", fill="both", expand=True)

        inner = tk.Frame(canvas_scroll, bg=PANEL)
        canvas_scroll.create_window((0, 0), window=inner, anchor="nw")

        self.canvas = FigureCanvasTkAgg(self.fig, master=inner)
        self.canvas.get_tk_widget().configure(bg=PANEL, highlightthickness=0)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        def _on_inner_configure(event):
            canvas_scroll.configure(scrollregion=canvas_scroll.bbox("all"))
        inner.bind("<Configure>", _on_inner_configure)

        def _on_mousewheel(event):
            canvas_scroll.yview_scroll(int(-1 * (event.delta / 120)), "units")
        canvas_scroll.bind_all("<MouseWheel>", _on_mousewheel)

        self.root.after(CHART_REFRESH_MS, self.refresh_chart)

    def _style_axis(self, ax, title, xlabel, ylabel):
        ax.clear()
        ax.set_facecolor(PANEL)
        ax.set_title(title, color=TEXT, fontsize=9, fontweight="bold")
        ax.set_xlabel(xlabel, color=MUTED, fontsize=7)
        ax.set_ylabel(ylabel, color=MUTED, fontsize=7)
        ax.tick_params(colors=MUTED, labelsize=7)
        for spine in ax.spines.values():
            spine.set_color(MUTED)
            spine.set_alpha(0.3)
        ax.grid(True, linewidth=0.4, color=MUTED, alpha=0.25)

    def _init_axes(self):
        self._style_axis(self.ax_vel, "Velocity", "Time (s)", "m/s")
        self._style_axis(self.ax_alt, "Altitude / FOM", "Time (s)", "altitude (m)")
        self._style_axis(self.ax_xy_t, "X, Y vs Time", "Time (s)", "m")
        self._style_axis(self.ax_pos, "Position Trajectory (XY)", "X (m)", "Y (m)")
        self._style_axis(self.ax_z, "Depth Z", "Time (s)", "z (m)")
        self._style_axis(self.ax_att, "Attitude", "Time (s)", "deg")
        self._style_axis(self.ax_std, "Position Std", "Time (s)", "std (m)")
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
            t_alt = list(self.t_alt)
            altitude, fom = list(self.altitude), list(self.fom)
            pos_x, pos_y = list(self.pos_x), list(self.pos_y)
            t_pos = list(self.t_pos)
            pos_z = list(self.pos_z)
            roll, pitch, yaw = list(self.roll), list(self.pitch), list(self.yaw)
            pos_std = list(self.pos_std)

        # 1) 速度
        self._style_axis(self.ax_vel, "Velocity", "Time (s)", "m/s")
        if t_vel:
            self.ax_vel.plot(t_vel, vx, label="vx", color=CYAN, linewidth=1.4)
            self.ax_vel.plot(t_vel, vy, label="vy", color=ACCENT, linewidth=1.4)
            self.ax_vel.plot(t_vel, vz, label="vz", color=ORANGE, linewidth=1.4)
            self.ax_vel.legend(loc="upper right", fontsize=7, facecolor=PANEL,
                                edgecolor=MUTED, labelcolor=TEXT)

        # 2) 高度 / 訊號品質（雙軸）
        self._style_axis(self.ax_alt, "Altitude / FOM", "Time (s)", "altitude (m)")
        if t_alt:
            self.ax_alt.plot(t_alt, altitude, label="altitude", color=CYAN, linewidth=1.4)
            ax_fom = getattr(self, "_ax_fom_twin", None)
            if ax_fom is None or ax_fom.figure is None:
                ax_fom = self.ax_alt.twinx()
                self._ax_fom_twin = ax_fom
            ax_fom.clear()
            ax_fom.set_facecolor(PANEL)
            ax_fom.tick_params(colors=MUTED, labelsize=7)
            ax_fom.set_ylabel("fom", color=MUTED, fontsize=7)
            for spine in ax_fom.spines.values():
                spine.set_color(MUTED)
                spine.set_alpha(0.3)
            ax_fom.plot(t_alt, fom, label="fom", color=ORANGE, linewidth=1.2, linestyle="--")
            lines1, labels1 = self.ax_alt.get_legend_handles_labels()
            lines2, labels2 = ax_fom.get_legend_handles_labels()
            self.ax_alt.legend(lines1 + lines2, labels1 + labels2, loc="upper right",
                                fontsize=7, facecolor=PANEL, edgecolor=MUTED, labelcolor=TEXT)

        # 3) 水平位置 X, Y 隨時間變化
        self._style_axis(self.ax_xy_t, "X, Y vs Time", "Time (s)", "m")
        if t_pos and pos_x:
            self.ax_xy_t.plot(t_pos, pos_x, label="x", color=CYAN, linewidth=1.4)
            self.ax_xy_t.plot(t_pos, pos_y, label="y", color=ACCENT, linewidth=1.4)
            self.ax_xy_t.legend(loc="upper right", fontsize=7, facecolor=PANEL,
                                 edgecolor=MUTED, labelcolor=TEXT)

        # 5) 水平軌跡
        self._style_axis(self.ax_pos, "Position Trajectory (XY)", "X (m)", "Y (m)")
        if pos_x:
            self.ax_pos.plot(pos_x, pos_y, marker="o", markersize=2, linewidth=1.2, color=CYAN)
            self.ax_pos.plot(pos_x[0], pos_y[0], "o", color=ACCENT, markersize=6, label="start")
            self.ax_pos.plot(pos_x[-1], pos_y[-1], "o", color=RED, markersize=6, label="current")
            self.ax_pos.legend(loc="upper right", fontsize=7, facecolor=PANEL,
                                edgecolor=MUTED, labelcolor=TEXT)

        # 4) 深度
        self._style_axis(self.ax_z, "Depth Z", "Time (s)", "z (m)")
        if t_pos and pos_z:
            self.ax_z.plot(t_pos, pos_z, color=PURPLE, linewidth=1.4)

        # 6) 姿態角
        self._style_axis(self.ax_att, "Attitude", "Time (s)", "deg")
        if t_pos and roll:
            self.ax_att.plot(t_pos, roll, label="roll", color=CYAN, linewidth=1.2)
            self.ax_att.plot(t_pos, pitch, label="pitch", color=ACCENT, linewidth=1.2)
            self.ax_att.plot(t_pos, yaw, label="yaw", color=ORANGE, linewidth=1.2)
            self.ax_att.legend(loc="upper right", fontsize=7, facecolor=PANEL,
                                edgecolor=MUTED, labelcolor=TEXT)

        # 7) 位置標準差
        self._style_axis(self.ax_std, "Position Std", "Time (s)", "std (m)")
        if t_pos and pos_std:
            self.ax_std.plot(t_pos, pos_std, color=RED, linewidth=1.4)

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
        self.btn_zero.config(state="disabled")

    # ==================== 功能一：開始擷取 15 秒（獨立函式） ====================
    def start_capture(self):
        """只負責『開始一輪 15 秒擷取』，不做任何清空以外的重置邏輯"""
        if self.running:
            return  # 已經在跑了，避免重複啟動

        self.session += 1
        session = self.session

        with self.data_lock:
            self.t_vel, self.vx, self.vy, self.vz = [], [], [], []
            self.t_alt, self.altitude, self.fom = [], [], []
            self.pos_x, self.pos_y = [], []
            self.t_pos, self.pos_z = [], []
            self.roll, self.pitch, self.yaw = [], [], []
            self.pos_std = []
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
        self.btn_zero.config(state="disabled")  # 連線成功後才開放（見 start_dvl_stream）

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
        self.btn_zero.config(state="disabled")

        with self.data_lock:
            records_copy = list(self.records)

        filename = self.export_csv(records_copy)
        if filename:
            self.update_status(session, f"擷取完成，已匯出 CSV：{filename}", ACCENT)
            self.append_log(session, f"[CSV 已匯出] {filename}", "info")
        else:
            self.update_status(session, "擷取完成，但本輪沒有收到任何資料。", ORANGE)

        self.btn_start.config(state="normal", text="開始擷取 15 秒")

    # ==================== 功能二：位置歸零（獨立函式，不中斷連線） ====================
    def zero_position(self):
        """透過現有 socket 送出 DVL A50 官方指令 reset_dead_reckoning，
        讓機器內部把死推算位置歸零；連線與資料接收完全不受影響，
        本地端只清空「軌跡/深度/姿態/標準差」這些以位置為基準的緩衝區，
        讓圖表能從新原點重新畫起，速度等其他資料照常持續累積。"""
        if not self.running or self.client is None:
            self.append_log(self.session, "尚未在擷取中或尚未連線，無法送出歸零指令。", "err")
            return

        session = self.session
        try:
            cmd_line = json.dumps({"command": "reset_dead_reckoning"}) + "\n"
            self.client.sendall(cmd_line.encode("utf-8"))
        except OSError as e:
            self.append_log(session, f"[歸零失敗] 指令傳送錯誤: {e}", "err")
            return

        with self.data_lock:
            self.pos_x.clear()
            self.pos_y.clear()
            self.pos_z.clear()
            # t_pos / roll / pitch / yaw / pos_std 是共用同一組時間軸的資料，
            # 一併清空以維持長度一致，姿態與標準差歸零後會馬上重新補上新的點
            self.t_pos.clear()
            self.roll.clear()
            self.pitch.clear()
            self.yaw.clear()
            self.pos_std.clear()

        self.pending_zero_ack = True
        self.append_log(session, "[已送出] reset_dead_reckoning 指令，等待 DVL 回覆確認...", "info")
        self.update_status(session, "已送出位置歸零指令，等待 DVL 確認中...", PURPLE)
        self.root.after(3000, lambda: self._check_zero_ack_timeout(session))

    def _check_zero_ack_timeout(self, session):
        """送出歸零指令 3 秒後仍未收到 DVL 的 response 封包，提醒使用者可能沒有成功，
        避免使用者誤以為『畫面顯示已送出』就等於『裝置已經真的歸零』。"""
        if session != self.session or not self.pending_zero_ack:
            return
        self.pending_zero_ack = False
        self.append_log(session,
                         "[ACK 逾時] 3 秒內未收到 DVL 對 reset_dead_reckoning 的回覆，"
                         "無法確認是否歸零成功，請檢查韌體版本或連線狀況。", "ack_fail")
        self.update_status(session, "未收到 DVL 歸零確認，無法保證已成功", ORANGE)

    def check_zero_ack(self, session, pkt):
        """檢查收到的封包是不是 DVL 針對 reset_dead_reckoning 指令的回覆。
        DVL A50 的協定會用 type == "response" 回報指令執行結果，常見欄位包含
        response_to / command / success，這裡盡量寬鬆比對以相容不同韌體版本。
        這是唯一能『真正確認』裝置端已經執行歸零的方法，不能只看本地端有沒有送出指令。"""
        if not self.pending_zero_ack or session != self.session:
            return
        if pkt.get("type") != "response":
            return
        cmd_name = pkt.get("response_to") or pkt.get("command") or pkt.get("cmd") or ""
        if "reset_dead_reckoning" not in str(cmd_name):
            return

        self.pending_zero_ack = False
        success = pkt.get("success", None)
        if success is True:
            self.append_log(session, "[ACK] ✔ DVL 已確認：位置歸零成功", "ack_ok")
            self.update_status(session, "DVL 已確認位置歸零成功", ACCENT)
        elif success is False:
            err_msg = pkt.get("error_message") or pkt.get("message") or "未知錯誤"
            self.append_log(session, f"[ACK] ✘ DVL 回報：位置歸零失敗（{err_msg}）", "ack_fail")
            self.update_status(session, f"DVL 回報位置歸零失敗：{err_msg}", RED)
        else:
            # 部分韌體版本可能不帶 success 欄位，只要有收到對應的 response 封包
            # 就代表指令確實被 DVL 接收並處理過，仍視為已確認收到
            self.append_log(session, "[ACK] DVL 已回覆 reset_dead_reckoning（未附成功旗標，內容如上）", "ack_ok")
            self.update_status(session, "DVL 已回覆歸零指令（詳見左側紀錄）", ACCENT)

    # ==================== 功能三：重置畫面（獨立函式，不會自動重新擷取） ====================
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
            self.t_alt, self.altitude, self.fom = [], [], []
            self.pos_x, self.pos_y = [], []
            self.t_pos, self.pos_z = [], []
            self.roll, self.pitch, self.yaw = [], [], []
            self.pos_std = []
            self.records = []
        self.packet_count = 0

        self.txt_display.delete("1.0", tk.END)
        self._init_axes()
        self.canvas.draw_idle()
        self.update_timer(DURATION)
        self.update_count(session)
        self.update_status(session, "已重置，請按下「開始擷取 15 秒」進行下一輪。", MUTED)
        self.btn_start.config(state="normal", text="開始擷取 15 秒")
        self.btn_zero.config(state="disabled")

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
    def _flatten_value(self, key, value, out):
        """遞迴攤平巢狀 list/dict，避免 CSV 欄位裡塞進整包 JSON 字串造成
        Excel 顯示亂碼；同時把浮點數統一四捨五入，避免超長小數位。"""
        if isinstance(value, dict):
            for k, v in value.items():
                self._flatten_value(f"{key}_{k}", v, out)
        elif isinstance(value, (list, tuple)):
            for i, v in enumerate(value):
                self._flatten_value(f"{key}_{i}", v, out)
        elif isinstance(value, bool):
            out[key] = value
        elif isinstance(value, float):
            out[key] = round(value, CSV_FLOAT_PRECISION)
        else:
            out[key] = value

    def flatten_packet(self, elapsed, pkt):
        """把一個原始封包（含可能的巢狀欄位）攤平成單層 dict，供 CSV 使用。"""
        flat = {"elapsed_s": round(elapsed, 3)}
        for k, v in pkt.items():
            self._flatten_value(k, v, flat)
        return flat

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

        # utf-8-sig：帶 BOM，讓 Excel 直接開啟中文欄位也不會變亂碼
        with open(filename, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, restval="")
            writer.writeheader()
            for r in records:
                writer.writerow(r)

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
            for k in ("roll", "pitch", "yaw"):
                p = fmt(k, width=6, prec=2)
                if p:
                    parts.append(p)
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
            self.root.after(0, lambda: self.btn_zero.config(state="normal"))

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
                    self.root.after(0, self.check_zero_ack, session, pkt)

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
            self.root.after(0, lambda: self.btn_zero.config(state="disabled"))
            self.root.after(0, self.append_log, session, "Socket 已關閉。", "info")

    def record_packet(self, session, pkt, t):
        """把封包存進：1) CSV 用的攤平紀錄  2) 各圖表用的數值緩衝區"""
        flat_record = self.flatten_packet(t, pkt)
        ptype = pkt.get("type")

        with self.data_lock:
            self.records.append(flat_record)

            if ptype == "velocity" and all(k in pkt for k in ("vx", "vy", "vz")):
                self.t_vel.append(t)
                self.vx.append(pkt["vx"])
                self.vy.append(pkt["vy"])
                self.vz.append(pkt["vz"])
                if "altitude" in pkt and "fom" in pkt:
                    self.t_alt.append(t)
                    self.altitude.append(pkt["altitude"])
                    self.fom.append(pkt["fom"])

            elif ptype == "position_local" and all(k in pkt for k in ("x", "y")):
                self.pos_x.append(pkt["x"])
                self.pos_y.append(pkt["y"])
                self.t_pos.append(t)
                self.pos_z.append(pkt.get("z", 0.0))
                self.roll.append(pkt.get("roll", 0.0))
                self.pitch.append(pkt.get("pitch", 0.0))
                self.yaw.append(pkt.get("yaw", 0.0))
                self.pos_std.append(pkt.get("std", 0.0))

        self.packet_count += 1
        self.root.after(0, self.update_count, session)


if __name__ == '__main__':
    root = tk.Tk()
    app = DVLApp(root)
    root.mainloop()