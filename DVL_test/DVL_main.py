import ctypes
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

# 防止跨路徑引用問題 (確保在任何環境/VS Code 中開啟均能正確 import)
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.append(current_dir)

from dvl_manager import DVLThreadManager

# Windows 高 DPI 顯示卡縮放處理
try:
    if sys.platform == "win32":
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

# UI 色彩定義
BG_MAIN = "#F8FAFC"
BG_CARD = "#FFFFFF"
BG_CONSOLE = "#1E293B"
COLOR_PRIMARY = "#2563EB"
COLOR_SECONDARY = "#0EA5E9"
COLOR_SUCCESS = "#059669"
COLOR_WARNING = "#D97706"
COLOR_DANGER = "#DC2626"
TEXT_MAIN = "#0F172A"
TEXT_MUTED = "#64748B"


class MainApp:

    def __init__(self, root):
        self.root = root
        self.root.title("DVL A50 水下監控系統主控台")
        self.root.geometry("880x660")
        self.root.configure(bg=BG_MAIN)

        self.dvl = DVLThreadManager()

        self._setup_styles()
        self._build_ui()

        # 開始定時檢查連線狀態
        self._update_connection_status()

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
            "Conn.TButton",
            background=COLOR_SUCCESS,
            foreground="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            padding=(10, 6),
            borderwidth=0,
        )
        style.configure(
            "Disconn.TButton",
            background=COLOR_DANGER,
            foreground="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            padding=(10, 6),
            borderwidth=0,
        )

        style.configure(
            "Vel.TButton",
            background=COLOR_PRIMARY,
            foreground="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            padding=(10, 8),
            borderwidth=0,
        )
        style.configure(
            "Pos.TButton",
            background=COLOR_SECONDARY,
            foreground="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            padding=(10, 8),
            borderwidth=0,
        )
        style.configure(
            "Att.TButton",
            background="#8B5CF6",
            foreground="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            padding=(10, 8),
            borderwidth=0,
        )
        style.configure(
            "Zero.TButton",
            background=COLOR_WARNING,
            foreground="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            padding=(10, 8),
            borderwidth=0,
        )

    def _build_ui(self):
        # 頁首 Header
        header = ttk.Frame(self.root, style="TFrame")
        header.pack(fill="x", padx=24, pady=(16, 8))

        ttk.Label(
            header, text="DVL A50 水下數據即時擷取與控制", style="Title.TLabel"
        ).pack(anchor="w")
        ttk.Label(
            header,
            text="Modular Fetching & Zero-Position Control Console",
            style="Sub.TLabel",
        ).pack(anchor="w")

        # 卡片 1: 連線控制區
        card_status = ttk.Frame(self.root, style="Card.TFrame", padding=12)
        card_status.pack(fill="x", padx=24, pady=6)

        self.lbl_status = ttk.Label(
            card_status,
            text="🔴 未連線 (請點擊連接)",
            style="Card.TLabel",
            font=("Segoe UI", 10, "bold"),
            foreground=COLOR_DANGER,
        )
        self.lbl_status.pack(side="left", padx=(0, 15))

        btn_conn = ttk.Button(
            card_status,
            text="🔌 連接 DVL",
            style="Conn.TButton",
            command=self.connect_dvl,
        )
        btn_conn.pack(side="left", padx=4)

        btn_disconn = ttk.Button(
            card_status,
            text="❌ 斷開連線",
            style="Disconn.TButton",
            command=self.disconnect_dvl,
        )
        btn_disconn.pack(side="left", padx=4)

        self.lbl_time = ttk.Label(
            card_status,
            text="上次動作: 無",
            style="Card.TLabel",
            font=("Segoe UI", 9),
        )
        self.lbl_time.pack(side="right")

        # 卡片 2: 四大功能按鈕區
        card_btn = ttk.Frame(self.root, style="Card.TFrame", padding=14)
        card_btn.pack(fill="x", padx=24, pady=6)

        btn_box = ttk.Frame(card_btn, style="Card.TFrame")
        btn_box.pack(anchor="center")

        ttk.Button(
            btn_box,
            text="🚀 抓取速度 (Velocity)",
            style="Vel.TButton",
            command=self.fetch_velocity,
        ).pack(side="left", padx=5)
        ttk.Button(
            btn_box,
            text="📍 抓取位置 (Position)",
            style="Pos.TButton",
            command=self.fetch_position,
        ).pack(side="left", padx=5)
        ttk.Button(
            btn_box,
            text="🧭 抓取姿態 (Attitude)",
            style="Att.TButton",
            command=self.fetch_attitude,
        ).pack(side="left", padx=5)

        self.btn_zero = ttk.Button(
            btn_box,
            text="🎯 位置歸零 (Reset)",
            style="Zero.TButton",
            command=self.zero_position,
        )
        self.btn_zero.pack(side="left", padx=5)

        # 卡片 3: 控制台 Console 輸出區
        card_display = ttk.Frame(self.root, style="Card.TFrame", padding=12)
        card_display.pack(fill="both", expand=True, padx=24, pady=(6, 16))

        ttk.Label(
            card_display,
            text=" 控制台輸出 (Console Log) ",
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
            padx=12,
            pady=10,
        )

        scrollbar_y = ttk.Scrollbar(
            text_frame, orient="vertical", command=self.txt_display.yview
        )
        self.txt_display.configure(yscrollcommand=scrollbar_y.set)

        scrollbar_y.pack(side="right", fill="y")
        self.txt_display.pack(side="left", fill="both", expand=True)

    def _update_connection_status(self):
        # 安全讀取 is_connected，確保絕對不崩潰
        is_conn = getattr(self.dvl, "is_connected", False)
        if is_conn:
            self.lbl_status.config(
                text=f"🟢 已連線 ({self.dvl.ip})", foreground=COLOR_SUCCESS
            )
        else:
            err = (
                f" ({self.dvl.last_error_msg})"
                if getattr(self.dvl, "last_error_msg", "")
                else ""
            )
            self.lbl_status.config(
                text=f"🔴 未連線{err}", foreground=COLOR_DANGER
            )

        self.root.after(1000, self._update_connection_status)

    def _get_timestamp(self):
        return (
            time.strftime("%H:%M:%S")
            + f".{int(time.time() * 1000) % 1000:03d}"
        )

    # ---------------- 按鈕事件處理 ----------------
    def connect_dvl(self):
        self.dvl.connect()
        self.txt_display.insert(
            tk.END,
            f"[{self._get_timestamp()}] 正在嘗試連線至 DVL ({self.dvl.ip}:{self.dvl.port})...\n",
        )

    def disconnect_dvl(self):
        self.dvl.disconnect()
        self.txt_display.insert(
            tk.END, f"[{self._get_timestamp()}] 已斷開 DVL 連線。\n"
        )

    def fetch_velocity(self):
        data = self.dvl.get_velocity()
        now_str = self._get_timestamp()
        self.lbl_time.config(text=f"上次動作: {now_str}")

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
                tk.END,
                "⚠️ 尚未接收到速度數據！請確認 DVL 已連線且正持續發送 velocity 封包。\n",
            )

    def fetch_position(self):
        data = self.dvl.get_position()
        now_str = self._get_timestamp()
        self.lbl_time.config(text=f"上次動作: {now_str}")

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
                tk.END,
                "⚠️ 尚未接收到位置數據！請確認 DVL 已連線且正發送 position_local 封包。\n",
            )

    def fetch_attitude(self):
        data = self.dvl.get_attitude()
        now_str = self._get_timestamp()
        self.lbl_time.config(text=f"上次動作: {now_str}")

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
                tk.END, "⚠️ 尚未接收到姿態數據！\n"
            )

    def zero_position(self):
        if not getattr(self.dvl, "is_connected", False):
            messagebox.showwarning("提示", "請先點擊『連接 DVL』成功連線後再發送歸零指令！")
            return

        self.btn_zero.config(state="disabled")
        threading.Thread(target=self._zero_thread, daemon=True).start()

    def _zero_thread(self):
        success, msg, ack_pkt = self.dvl.reset_dead_reckoning(timeout=3.0)
        self.root.after(
            0, lambda: self._on_zero_finished(success, msg, ack_pkt)
        )

    def _on_zero_finished(self, success, msg, ack_pkt):
        self.btn_zero.config(state="normal")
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
        self.dvl.disconnect()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = MainApp(root)
    root.mainloop()