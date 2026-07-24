import ctypes
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from dvl_manager import DVLThreadManager

# ---------------- 高 DPI 解析度優化 ----------------
try:
    if sys.platform == "win32":
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

# ---------------- 明亮淺色風格配色定義 ----------------
BG_MAIN = "#F8FAFC"  # 主背景：極淺灰藍 (Slate 50)
BG_CARD = "#FFFFFF"  # 卡片背景：純白
BG_CONSOLE = "#1E293B"  # 控制台終端：深色 (對比清晰)
COLOR_PRIMARY = "#2563EB"  # 主按鈕：湛藍 (Royal Blue)
COLOR_SECONDARY = "#0EA5E9"  # 次按鈕：天藍 (Sky Blue)
COLOR_SUCCESS = "#059669"  # 歸零按鈕/成功狀態：翡翠綠 (Emerald)
COLOR_WARNING = "#D97706"  # 警告黃
COLOR_DANGER = "#DC2626"  # 錯誤紅
TEXT_MAIN = "#0F172A"  # 深色主文字 (Slate 900)
TEXT_MUTED = "#64748B"  # 灰色次要文字 (Slate 500)


class MainApp:

    def __init__(self, root):
        self.root = root
        self.root.title("DVL A50 水下監控系統主控台")
        self.root.geometry("850x620")
        self.root.configure(bg=BG_MAIN)

        # 啟動 DVL 背景線程
        self.dvl = DVLThreadManager()
        self.dvl.start()

        self._setup_styles()
        self._build_ui()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure("TFrame", background=BG_MAIN)
        style.configure("Card.TFrame", background=BG_CARD)

        style.configure(
            "Title.TLabel",
            background=BG_MAIN,
            foreground=TEXT_MAIN,
            font=("Segoe UI", 16, "bold"),
        )
        style.configure(
            "Sub.TLabel",
            background=BG_MAIN,
            foreground=TEXT_MUTED,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Card.TLabel",
            background=BG_CARD,
            foreground=TEXT_MAIN,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Status.TLabel",
            background=BG_CARD,
            foreground=COLOR_SUCCESS,
            font=("Segoe UI", 10, "bold"),
        )

        # ---- 各按鈕樣式定義 ----
        # 1. 速度按鈕 (Primary Blue)
        style.configure(
            "Vel.TButton",
            background=COLOR_PRIMARY,
            foreground="#FFFFFF",
            font=("Segoe UI", 10, "bold"),
            padding=(12, 8),
            borderwidth=0,
        )
        style.map("Vel.TButton", background=[("active", "#1D4ED8")])

        # 2. 位置按鈕 (Secondary Sky Blue)
        style.configure(
            "Pos.TButton",
            background=COLOR_SECONDARY,
            foreground="#FFFFFF",
            font=("Segoe UI", 10, "bold"),
            padding=(12, 8),
            borderwidth=0,
        )
        style.map("Pos.TButton", background=[("active", "#0284C7")])

        # 3. 姿態按鈕 (Purple)
        style.configure(
            "Att.TButton",
            background="#8B5CF6",
            foreground="#FFFFFF",
            font=("Segoe UI", 10, "bold"),
            padding=(12, 8),
            borderwidth=0,
        )
        style.map("Att.TButton", background=[("active", "#7C3AED")])

        # 4. 歸零按鈕 (Emerald Green)
        style.configure(
            "Zero.TButton",
            background=COLOR_SUCCESS,
            foreground="#FFFFFF",
            font=("Segoe UI", 10, "bold"),
            padding=(12, 8),
            borderwidth=0,
        )
        style.map(
            "Zero.TButton",
            background=[("active", "#047857"), ("disabled", "#CBD5E1")],
        )

    def _build_ui(self):
        # ---- 頂部 Title ----
        header = ttk.Frame(self.root, style="TFrame")
        header.pack(fill="x", padx=24, pady=(20, 10))

        ttk.Label(
            header, text="DVL A50 水下數據即時擷取與控制", style="Title.TLabel"
        ).pack(anchor="w")
        ttk.Label(
            header,
            text="Modular Fetching & Zero-Position Control Console",
            style="Sub.TLabel",
        ).pack(anchor="w")

        # ---- 卡片 1: 狀態資訊列 ----
        card_status = ttk.Frame(self.root, style="Card.TFrame", padding=12)
        card_status.pack(fill="x", padx=24, pady=6)

        self.lbl_status = ttk.Label(
            card_status,
            text="🟢 系統狀態: DVL 背景數據監聽中...",
            style="Status.TLabel",
        )
        self.lbl_status.pack(side="left")

        self.lbl_time = ttk.Label(
            card_status,
            text="上次擷取: 尚未動作",
            style="Card.TLabel",
            font=("Segoe UI", 9),
        )
        self.lbl_time.pack(side="right")

        # ---- 卡片 2: 四大核心功能按鈕區 (區分成三抓取 + 一歸零) ----
        card_btn = ttk.Frame(self.root, style="Card.TFrame", padding=14)
        card_btn.pack(fill="x", padx=24, pady=6)

        btn_box = ttk.Frame(card_btn, style="Card.TFrame")
        btn_box.pack(anchor="center")

        # 1. 抓速度
        btn_vel = ttk.Button(
            btn_box,
            text="🚀 抓取速度 (Velocity)",
            style="Vel.TButton",
            command=self.fetch_velocity,
        )
        btn_vel.pack(side="left", padx=6)

        # 2. 抓位置
        btn_pos = ttk.Button(
            btn_box,
            text="📍 抓取位置 (Position)",
            style="Pos.TButton",
            command=self.fetch_position,
        )
        btn_pos.pack(side="left", padx=6)

        # 3. 抓姿態
        btn_att = ttk.Button(
            btn_box,
            text="🧭 抓取姿態 (Roll/Pitch/Yaw)",
            style="Att.TButton",
            command=self.fetch_attitude,
        )
        btn_att.pack(side="left", padx=6)

        # 4. 位置歸零
        self.btn_zero = ttk.Button(
            btn_box,
            text="🎯 位置歸零 (Reset)",
            style="Zero.TButton",
            command=self.zero_position,
        )
        self.btn_zero.pack(side="left", padx=6)

        # ---- 卡片 3: 控制台 Log 區 ----
        card_display = ttk.Frame(self.root, style="Card.TFrame", padding=12)
        card_display.pack(fill="both", expand=True, padx=24, pady=(6, 20))

        ttk.Label(
            card_display,
            text=" 擷取結果與封包日誌 (Console Output) ",
            style="Card.TLabel",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))

        text_frame = tk.Frame(card_display, bg=BG_CONSOLE)
        text_frame.pack(fill="both", expand=True)

        self.txt_display = tk.Text(
            text_frame,
            wrap="none",
            font=("Consolas", 10),
            bg=BG_CONSOLE,
            fg="#F8FAFC",
            insertbackground="#38BDF8",
            borderwidth=0,
            highlightthickness=0,
            padx=12,
            pady=10,
        )

        scrollbar_y = ttk.Scrollbar(
            text_frame, orient="vertical", command=self.txt_display.yview
        )
        self.txt_display.configure(yscrollcommand=scrollbar_y.set)

        scrollbar_y.pack(side="right", fill="y")
        self.txt_display.pack(side="left", fill="both", expand=True)

    def _get_timestamp(self):
        return (
            time.strftime("%H:%M:%S")
            + f".{int(time.time() * 1000) % 1000:03d}"
        )

    # ---------------- 業務邏輯：三分法數據獨立讀取 ----------------
    def fetch_velocity(self):
        """【按鈕 1】專門讀取速度"""
        data = self.dvl.get_velocity()
        now_str = self._get_timestamp()
        self.lbl_time.config(text=f"上次擷取: {now_str} (速度)")

        self.txt_display.delete("1.0", tk.END)
        self.txt_display.insert(
            tk.END, f"[{now_str}] 擷取【速度數據 Velocity】\n"
        )
        self.txt_display.insert(tk.END, "=" * 55 + "\n")

        if data:
            self.txt_display.insert(
                tk.END, f" ▸ vx       : {data.get('vx', 0.0):+.4f} m/s\n"
            )
            self.txt_display.insert(
                tk.END, f" ▸ vy       : {data.get('vy', 0.0):+.4f} m/s\n"
            )
            self.txt_display.insert(
                tk.END, f" ▸ vz       : {data.get('vz', 0.0):+.4f} m/s\n"
            )
            self.txt_display.insert(
                tk.END, f" ▸ altitude : {data.get('altitude', 0.0):.2f} m\n"
            )
            self.txt_display.insert(
                tk.END, f" ▸ fom      : {data.get('fom', 0.0):.3f}\n"
            )
        else:
            self.txt_display.insert(
                tk.END, "⚠️ 尚未接收到速度封包 (velocity)\n"
            )

    def fetch_position(self):
        """【按鈕 2】專門讀取位置"""
        data = self.dvl.get_position()
        now_str = self._get_timestamp()
        self.lbl_time.config(text=f"上次擷取: {now_str} (位置)")

        self.txt_display.delete("1.0", tk.END)
        self.txt_display.insert(
            tk.END, f"[{now_str}] 擷取【位置數據 Position】\n"
        )
        self.txt_display.insert(tk.END, "=" * 55 + "\n")

        if data:
            self.txt_display.insert(
                tk.END, f" ▸ X (East)  : {data.get('x', 0.0):+.3f} m\n"
            )
            self.txt_display.insert(
                tk.END, f" ▸ Y (North) : {data.get('y', 0.0):+.3f} m\n"
            )
            self.txt_display.insert(
                tk.END, f" ▸ Z (Depth) : {data.get('z', 0.0):+.3f} m\n"
            )
            self.txt_display.insert(
                tk.END, f" ▸ std (標差) : {data.get('std', 0.0):.3f} m\n"
            )
        else:
            self.txt_display.insert(
                tk.END, "⚠️ 尚未接收到位置封包 (position_local)\n"
            )

    def fetch_attitude(self):
        """【按鈕 3】專門讀取姿態 (Roll / Pitch / Yaw)"""
        data = self.dvl.get_attitude()
        now_str = self._get_timestamp()
        self.lbl_time.config(text=f"上次擷取: {now_str} (姿態)")

        self.txt_display.delete("1.0", tk.END)
        self.txt_display.insert(
            tk.END, f"[{now_str}] 擷取【姿態角 Attitude】\n"
        )
        self.txt_display.insert(tk.END, "=" * 55 + "\n")

        if data:
            self.txt_display.insert(
                tk.END, f" ▸ Roll  (滾轉) : {data.get('roll', 0.0):+.2f}°\n"
            )
            self.txt_display.insert(
                tk.END, f" ▸ Pitch (俯仰) : {data.get('pitch', 0.0):+.2f}°\n"
            )
            self.txt_display.insert(
                tk.END, f" ▸ Yaw   (偏航) : {data.get('yaw', 0.0):+.2f}°\n"
            )
        else:
            self.txt_display.insert(
                tk.END, "⚠️ 尚未接收到姿態資料 (position_local)\n"
            )

    def zero_position(self):
        """觸發位置歸零"""
        self.btn_zero.config(state="disabled")
        self.lbl_status.config(
            text="⏳ 系統狀態: 正在發送歸零指令至 DVL...",
            foreground=COLOR_WARNING,
        )

        threading.Thread(target=self._zero_thread, daemon=True).start()

    def _zero_thread(self):
        success, msg, ack_pkt = self.dvl.reset_dead_reckoning(timeout=3.0)
        self.root.after(
            0, lambda: self._on_zero_finished(success, msg, ack_pkt)
        )

    def _on_zero_finished(self, success, msg, ack_pkt):
        self.btn_zero.config(state="normal")

        if success:
            self.lbl_status.config(
                text="🟢 系統狀態: DVL 位置歸零成功！",
                foreground=COLOR_SUCCESS,
            )
        else:
            self.lbl_status.config(
                text=f"🔴 系統狀態: 歸零失敗 ({msg})", foreground=COLOR_DANGER
            )

        self.txt_display.delete("1.0", tk.END)
        self.txt_display.insert(
            tk.END, f"【 DVL 位置歸零指令回應 】\n{msg}\n"
        )
        self.txt_display.insert(tk.END, "-" * 55 + "\n")

        if ack_pkt:
            self.txt_display.insert(
                tk.END, f"官方 ACK 封包回應:\n{ack_pkt}\n"
            )

        if success:
            messagebox.showinfo("成功", "DVL 死推算位置已成功歸零！")
        else:
            messagebox.showwarning("提示", f"歸零結果: {msg}")

    def on_close(self):
        self.dvl.stop()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = MainApp(root)
    root.mainloop()