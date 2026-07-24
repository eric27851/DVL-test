import ctypes
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

# 匯入先前寫好的背景管理器
from dvl_manager import DVLThreadManager

# ---------------- 1. 高 DPI 解析度優化 (防止介面模糊) ----------------
try:
    if sys.platform == "win32":
        # 告訴 Windows 系統，這個應用程式支援高 DPI 縮放，畫面文字不失真
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

# ---------------- 2. 現代深色配色定義 ----------------
BG_MAIN = "#0F172A"  # 墨藍色主背景 (Slate 900)
BG_CARD = "#1E293B"  # 卡片面板背景 (Slate 800)
BG_TEXT = "#020617"  # 黑色控制台背景 (Slate 950)
COLOR_PRIMARY = "#06B6D4"  # 主亮點青色 (Cyan 500)
COLOR_SUCCESS = "#10B981"  # 成功綠色 (Emerald 500)
COLOR_WARNING = "#F59E0B"  # 警告橘黃色 (Amber 500)
COLOR_DANGER = "#EF4444"  # 錯誤紅色 (Red 500)
TEXT_MAIN = "#F8FAFC"  # 主文字白色 (Slate 50)
TEXT_MUTED = "#94A3B8"  # 次要文字灰藍色 (Slate 400)


class MainApp:

    def __init__(self, root):
        self.root = root
        self.root.title("DVL A50 系統主控台")
        self.root.geometry("800x580")
        self.root.configure(bg=BG_MAIN)

        # 啟動 DVL 背景監聽線程
        self.dvl = DVLThreadManager()
        self.dvl.start()

        # 建立 UI 樣式與元件
        self._setup_styles()
        self._build_ui()

        # 視窗關閉處理
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _setup_styles(self):
        """設定 ttk 控制項的整體質感樣式"""
        style = ttk.Style()
        style.theme_use("clam")

        # 通用背景
        style.configure("TFrame", background=BG_MAIN)
        style.configure("Card.TFrame", background=BG_CARD)

        # 標籤樣式
        style.configure("Title.TLabel", background=BG_MAIN, foreground=TEXT_MAIN, font=("Segoe UI", 16, "bold"))
        style.configure("Sub.TLabel", background=BG_MAIN, foreground=TEXT_MUTED, font=("Segoe UI", 9))
        style.configure("Card.TLabel", background=BG_CARD, foreground=TEXT_MAIN, font=("Segoe UI", 10))
        style.configure("Status.TLabel", background=BG_CARD, foreground=COLOR_SUCCESS, font=("Segoe UI", 10, "bold"))

        # 按鈕樣式 (一般/歸零)
        style.configure(
            "Primary.TButton",
            background=COLOR_PRIMARY,
            foreground="#000000",
            font=("Segoe UI", 10, "bold"),
            padding=(16, 8),
            borderwidth=0,
        )
        style.map("Primary.TButton", background=[("active", "#22D3EE"), ("disabled", "#334155")])

        style.configure(
            "Warning.TButton",
            background=COLOR_WARNING,
            foreground="#000000",
            font=("Segoe UI", 10, "bold"),
            padding=(16, 8),
            borderwidth=0,
        )
        style.map("Warning.TButton", background=[("active", "#FBBF24"), ("disabled", "#334155")])

    def _build_ui(self):
        """建構卡片式主介面"""
        # ---- 頂部 Title 區域 ----
        header = ttk.Frame(self.root, style="TFrame")
        header.pack(fill="x", padx=24, pady=(20, 10))

        ttk.Label(header, text="DVL A50 水下定位控制系統", style="Title.TLabel").pack(anchor="w")
        ttk.Label(header, text="Background Monitoring & Control Console", style="Sub.TLabel").pack(anchor="w")

        # ---- 卡片 1: 狀態資訊列 ----
        card_status = ttk.Frame(self.root, style="Card.TFrame", padding=14)
        card_status.pack(fill="x", padx=24, pady=8)

        self.lbl_status = ttk.Label(card_status, text="🟢 系統狀態: DVL 背景持續監聽中...", style="Status.TLabel")
        self.lbl_status.pack(side="left")

        self.lbl_time = ttk.Label(card_status, text="上次快照: 尚未擷取", style="Card.TLabel", font=("Segoe UI", 9))
        self.lbl_time.pack(side="right")

        # ---- 卡片 2: 功能控制按鈕區 ----
        card_btn = ttk.Frame(self.root, style="Card.TFrame", padding=16)
        card_btn.pack(fill="x", padx=24, pady=8)

        btn_box = ttk.Frame(card_btn, style="Card.TFrame")
        btn_box.pack(anchor="center")

        self.btn_snapshot = ttk.Button(
            btn_box,
            text="⚡ 擷取當下最新數據",
            style="Primary.TButton",
            command=self.on_click_get_snapshot,
        )
        self.btn_snapshot.pack(side="left", padx=12)

        self.btn_zero = ttk.Button(
            btn_box,
            text="🎯 姿態/位置歸零 (Reset)",
            style="Warning.TButton",
            command=self.on_click_zero_position,
        )
        self.btn_zero.pack(side="left", padx=12)

        # ---- 卡片 3: 數據資訊輸出主面板 ----
        card_display = ttk.Frame(self.root, style="Card.TFrame", padding=12)
        card_display.pack(fill="both", expand=True, padx=24, pady=(8, 20))

        ttk.Label(card_display, text=" 即時封包數據日誌 (Packet Log) ", style="Card.TLabel", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))

        # 終端機風格文字框
        text_frame = tk.Frame(card_display, bg=BG_TEXT)
        text_frame.pack(fill="both", expand=True)

        self.txt_display = tk.Text(
            text_frame,
            wrap="none",
            font=("Consolas", 10),
            bg=BG_TEXT,
            fg=TEXT_MAIN,
            insertbackground=COLOR_PRIMARY,
            borderwidth=0,
            highlightthickness=0,
            padx=12,
            pady=10,
        )

        scrollbar_y = ttk.Scrollbar(text_frame, orient="vertical", command=self.txt_display.yview)
        self.txt_display.configure(yscrollcommand=scrollbar_y.set)

        scrollbar_y.pack(side="right", fill="y")
        self.txt_display.pack(side="left", fill="both", expand=True)

    # ---------------- 業務邏輯與回呼 ----------------
    def on_click_get_snapshot(self):
        """0秒延遲：瞬間獲取當下最新數據"""
        latest_pkt = self.dvl.get_latest_data()
        now_str = time.strftime("%H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"

        self.lbl_time.config(text=f"上次快照: {now_str}")
        self.txt_display.delete("1.0", tk.END)

        if latest_pkt:
            pkt_type = latest_pkt.get("type", "unknown")
            self.txt_display.insert(tk.END, f"[{now_str}] 成功讀取最新 DVL 封包\n", "info")
            self.txt_display.insert(tk.END, f"封包類型 (type): {pkt_type}\n")
            self.txt_display.insert(tk.END, "=" * 60 + "\n")

            if pkt_type == "velocity":
                self.txt_display.insert(tk.END, f"▸ 速度 vx: {latest_pkt.get('vx'):+.4f} m/s\n")
                self.txt_display.insert(tk.END, f"▸ 速度 vy: {latest_pkt.get('vy'):+.4f} m/s\n")
                self.txt_display.insert(tk.END, f"▸ 速度 vz: {latest_pkt.get('vz'):+.4f} m/s\n")
                self.txt_display.insert(tk.END, f"▸ 高度 altitude: {latest_pkt.get('altitude'):.2f} m\n")
            elif pkt_type == "position_local":
                self.txt_display.insert(tk.END, f"▸ 位置 X: {latest_pkt.get('x'):+.3f} m\n")
                self.txt_display.insert(tk.END, f"▸ 位置 Y: {latest_pkt.get('y'):+.3f} m\n")
                self.txt_display.insert(tk.END, f"▸ 深度 Z: {latest_pkt.get('z'):+.3f} m\n")

            self.txt_display.insert(tk.END, f"\n[完整 JSON Payload]\n{latest_pkt}\n")
        else:
            self.txt_display.insert(tk.END, "⚠️ 警告：目前背景尚未接收到任何 DVL 封包，請確認網路與 DVL 狀況。\n")

    def on_click_zero_position(self):
        """觸發位置歸零"""
        self.btn_zero.config(state="disabled")
        self.lbl_status.config(text="⏳ 系統狀態: 正在發送歸零指令至 DVL...", foreground=COLOR_WARNING)

        threading.Thread(target=self._zero_thread, daemon=True).start()

    def _zero_thread(self):
        success, msg, ack_pkt = self.dvl.reset_dead_reckoning(timeout=3.0)
        self.root.after(0, lambda: self._on_zero_finished(success, msg, ack_pkt))

    def _on_zero_finished(self, success, msg, ack_pkt):
        self.btn_zero.config(state="normal")

        if success:
            self.lbl_status.config(text="🟢 系統狀態: DVL 位置歸零成功！", foreground=COLOR_SUCCESS)
        else:
            self.lbl_status.config(text=f"🔴 系統狀態: 歸零未確認 ({msg})", foreground=COLOR_DANGER)

        self.txt_display.delete("1.0", tk.END)
        self.txt_display.insert(tk.END, f"【 DVL 位置歸零指令回應 】\n{msg}\n")
        self.txt_display.insert(tk.END, "-" * 60 + "\n")

        if ack_pkt:
            self.txt_display.insert(tk.END, f"官方 ACK 封包回應:\n{ack_pkt}\n")

        if success:
            messagebox.showinfo("成功", "DVL死推算位置與姿態已成功歸零！")
        else:
            messagebox.showwarning("提示", f"歸零執行狀況: {msg}")

    def on_close(self):
        self.dvl.stop()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = MainApp(root)
    root.mainloop()