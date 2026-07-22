import csv
from datetime import datetime
import json
import os
import socket
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

# DVL A50 預設網路設定
DVL_IP = "192.168.2.95"
DVL_PORT = 16171
RECORD_DURATION = 15.0  # 數據擷取時間：15 秒


class DVLApp:

    def __init__(self, root):
        self.root = root
        self.root.title("Water Linked DVL A50 數據擷取與分析系統 (完整防卡死版)")
        self.root.geometry("1100x850")

        self.is_running = False
        self.received_data = []

        # 圖表數據快取
        self.time_list = []
        self.vx_list, self.vy_list, self.vz_list = [], [], []
        self.x_list, self.y_list, self.z_list = [], [], []
        self.roll_list, self.pitch_list, self.yaw_list = [], [], []
        self.alt_list = []

        self.setup_ui()

    def setup_ui(self):
        # --- 控制面板 ---
        control_frame = ttk.LabelFrame(self.root, text=" 系統控制 Panel ", padding=10)
        control_frame.pack(fill="x", padx=10, pady=5)

        # 1. 測試連線按鈕
        self.btn_ping = ttk.Button(
            control_frame,
            text="🔌 測試連線 (Check)",
            command=self.check_connection,
        )
        self.btn_ping.pack(side="left", padx=5)

        # 2. 重置位置按鈕
        self.btn_reset = ttk.Button(
            control_frame,
            text="🔄 手動重置位置 (Reset)",
            command=self.send_reset_cmd,
        )
        self.btn_reset.pack(side="left", padx=5)

        # 3. 連線抓取 15 秒數據按鈕
        self.btn_start = ttk.Button(
            control_frame,
            text="🚀 連線 DVL 抓取 15 秒數據",
            command=self.start_recording,
        )
        self.btn_start.pack(side="left", padx=5)

        self.lbl_status = ttk.Label(
            control_frame,
            text="狀態: 待命（建議先按『測試連線』確認訊號）",
            font=("Arial", 10, "bold"),
        )
        self.lbl_status.pack(side="left", padx=15)

        # --- 多圖表區域 (4 個圖表) ---
        chart_frame = ttk.Frame(self.root)
        chart_frame.pack(fill="both", expand=True, padx=10, pady=5)

        self.fig, ((self.ax_vel, self.ax_pos), (self.ax_att, self.ax_alt)) = (
            plt.subplots(2, 2, figsize=(10, 6))
        )
        self.fig.tight_layout(pad=3.0)

        # 初始化圖表格式
        self.ax_vel.set_title("Velocity (m/s)")
        self.ax_vel.grid(True)
        self.ax_pos.set_title("Position (m)")
        self.ax_pos.grid(True)
        self.ax_att.set_title("Attitude Angles (deg)")
        self.ax_att.grid(True)
        self.ax_alt.set_title("Altitude / Distance to Bottom (m)")
        self.ax_alt.grid(True)

        self.canvas = FigureCanvasTkAgg(self.fig, master=chart_frame)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

    def check_connection(self):
        """測試是否能正常連接 DVL 並接收資料 packets"""

        def run_ping():
            self.lbl_status.config(
                text="狀態: 正在測試連線...", foreground="orange"
            )
            s = None
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.settimeout(5.0)  # 5 秒測試超時
                s.connect((DVL_IP, DVL_PORT))

                raw_data = s.recv(1024)

                # 優雅關閉連線
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                s.close()

                if raw_data:
                    self.lbl_status.config(
                        text=f"狀態: 🟢 連線成功！DVL 訊號正常 ({DVL_IP}:{DVL_PORT})",
                        foreground="green",
                    )
                    messagebox.showinfo(
                        "連線成功",
                        f"成功連線至 DVL ({DVL_IP}:{DVL_PORT})！\n已順利接收到 JSON 資料封包。",
                    )
                else:
                    self.lbl_status.config(
                        text="狀態: 🔴 連線成功但無數據傳回",
                        foreground="red",
                    )
            except Exception as e:
                if s:
                    try:
                        s.close()
                    except Exception:
                        pass
                self.lbl_status.config(
                    text="狀態: 🔴 連線失敗 (Time out)", foreground="red"
                )
                messagebox.showerror(
                    "連線失敗",
                    f"無法連線至 {DVL_IP}:{DVL_PORT}\n錯誤訊息: {e}\n\n"
                    f"排查建議：\n1. 請確認工作管理員中沒有殘留的 Python 背景程序\n2. 請至 DVL 網頁確認 TCP JSON 輸出為 Enabled",
                )

        threading.Thread(target=run_ping, daemon=True).start()

    def send_reset_cmd(self):
        """發送 Reset 指令至 DVL"""

        def run_reset():
            s = None
            try:
                self.lbl_status.config(
                    text="狀態: 正在發送 Reset 指令...", foreground="orange"
                )
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.settimeout(5.0)
                s.connect((DVL_IP, DVL_PORT))

                reset_msg = (
                    json.dumps({"command": "reset_dead_reckoning"}) + "\n"
                )
                s.sendall(reset_msg.encode("utf-8"))

                try:
                    s.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                s.close()

                self.lbl_status.config(
                    text="狀態: 位置重置成功！", foreground="green"
                )
                messagebox.showinfo("成功", "已成功向 DVL 發送重置指令！")
            except Exception as e:
                if s:
                    try:
                        s.close()
                    except Exception:
                        pass
                self.lbl_status.config(
                    text="狀態: 重置失敗 (無法連線)", foreground="red"
                )
                messagebox.showerror(
                    "連線失敗", f"無法連線至 {DVL_IP}:{DVL_PORT}\n錯誤: {e}"
                )

        threading.Thread(target=run_reset, daemon=True).start()

    def start_recording(self):
        if self.is_running:
            return

        self.is_running = True
        self.btn_start.config(state="disabled")
        self.lbl_status.config(
            text="狀態: 正在連線並擷取 15 秒數據中...", foreground="blue"
        )

        self.clear_data_buffers()
        threading.Thread(target=self.receive_thread, daemon=True).start()

    def clear_data_buffers(self):
        self.received_data.clear()
        self.time_list.clear()
        self.vx_list.clear()
        self.vy_list.clear()
        self.vz_list.clear()
        self.x_list.clear()
        self.y_list.clear()
        self.z_list.clear()
        self.roll_list.clear()
        self.pitch_list.clear()
        self.yaw_list.clear()
        self.alt_list.clear()

    def receive_thread(self):
        client = None
        try:
            client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            client.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            client.settimeout(10.0)  # 設定寬鬆連線超時，與原始腳本一致

            print(f"嘗試建立 Socket 連線至 {DVL_IP}:{DVL_PORT}...")
            client.connect((DVL_IP, DVL_PORT))
            print("✅ 成功連線，開始讀取串流資料...")

            client.settimeout(2.0)  # 接收階段容錯時間

            start_time = time.time()
            buffer = ""

            while True:
                elapsed = time.time() - start_time
                if elapsed >= RECORD_DURATION:
                    break

                try:
                    raw_data = client.recv(1024)
                    if not raw_data:
                        break
                    buffer += raw_data.decode("utf-8", errors="ignore")

                    while "\n" in buffer:
                        line, buffer = buffer.split("\n", 1)
                        line = line.strip()
                        if line:
                            try:
                                pkt = json.loads(line)
                                self.parse_and_store_pkt(pkt, elapsed)
                            except json.JSONDecodeError:
                                pass
                except socket.timeout:
                    # 允許短暫無封包狀態，繼續執行直至 15 秒結束
                    continue

            # 確實關閉 Socket
            try:
                client.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            client.close()
            client = None

            # 自動儲存 CSV 並更新 UI
            csv_path = self.save_to_csv()
            self.root.after(0, self.update_ui_after_finish, csv_path)

        except Exception as e:
            if client:
                try:
                    client.close()
                except Exception:
                    pass
            self.root.after(0, self.handle_error, str(e))

    def parse_and_store_pkt(self, pkt, elapsed):
        pkt["recv_elapsed_time"] = round(elapsed, 3)
        self.received_data.append(pkt)

        self.time_list.append(elapsed)

        # 解析速度與高度
        self.vx_list.append(
            pkt.get("vx", self.vx_list[-1] if self.vx_list else 0.0)
        )
        self.vy_list.append(
            pkt.get("vy", self.vy_list[-1] if self.vy_list else 0.0)
        )
        self.vz_list.append(
            pkt.get("vz", self.vz_list[-1] if self.vz_list else 0.0)
        )
        self.alt_list.append(
            pkt.get("altitude", self.alt_list[-1] if self.alt_list else 0.0)
        )

        # 解析位置與姿態
        self.x_list.append(pkt.get("x", self.x_list[-1] if self.x_list else 0.0))
        self.y_list.append(pkt.get("y", self.y_list[-1] if self.y_list else 0.0))
        self.z_list.append(pkt.get("z", self.z_list[-1] if self.z_list else 0.0))
        self.roll_list.append(
            pkt.get("roll", self.roll_list[-1] if self.roll_list else 0.0)
        )
        self.pitch_list.append(
            pkt.get("pitch", self.pitch_list[-1] if self.pitch_list else 0.0)
        )
        self.yaw_list.append(
            pkt.get("yaw", self.yaw_list[-1] if self.yaw_list else 0.0)
        )

    def update_ui_after_finish(self, csv_path):
        self.is_running = False
        self.btn_start.config(state="normal")

        filename_only = os.path.basename(csv_path)
        self.lbl_status.config(
            text=f"狀態: 完成！數據已存入 {filename_only}", foreground="green"
        )

        # 刷新所有 4 個圖表
        self.ax_vel.clear()
        self.ax_pos.clear()
        self.ax_att.clear()
        self.ax_alt.clear()

        # 1. 速度圖
        self.ax_vel.plot(self.time_list, self.vx_list, label="Vx", color="r")
        self.ax_vel.plot(self.time_list, self.vy_list, label="Vy", color="g")
        self.ax_vel.plot(self.time_list, self.vz_list, label="Vz", color="b")
        self.ax_vel.set_title("Velocity (m/s)")
        self.ax_vel.legend(loc="upper right")
        self.ax_vel.grid(True)

        # 2. 位置圖
        self.ax_pos.plot(self.time_list, self.x_list, label="X", color="purple")
        self.ax_pos.plot(self.time_list, self.y_list, label="Y", color="orange")
        self.ax_pos.plot(self.time_list, self.z_list, label="Z", color="cyan")
        self.ax_pos.set_title("Position (m)")
        self.ax_pos.legend(loc="upper right")
        self.ax_pos.grid(True)

        # 3. 姿態圖
        self.ax_att.plot(
            self.time_list, self.roll_list, label="Roll", color="brown"
        )
        self.ax_att.plot(
            self.time_list, self.pitch_list, label="Pitch", color="teal"
        )
        self.ax_att.plot(
            self.time_list, self.yaw_list, label="Yaw", color="magenta"
        )
        self.ax_att.set_title("Attitude Angles (deg)")
        self.ax_att.legend(loc="upper right")
        self.ax_att.grid(True)

        # 4. 高度圖
        self.ax_alt.plot(
            self.time_list, self.alt_list, label="Altitude", color="darkgreen"
        )
        self.ax_alt.set_title("Altitude / Distance to Bottom (m)")
        self.ax_alt.set_xlabel("Time (s)")
        self.ax_alt.legend(loc="upper right")
        self.ax_alt.grid(True)

        self.canvas.draw()
        messagebox.showinfo(
            "完成",
            f"15 秒數據擷取完成！\n共抓取 {len(self.received_data)} 筆資料。\n\nCSV 儲存路徑:\n{csv_path}",
        )

    def save_to_csv(self):
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"DVL_Full_15s_{timestamp_str}.csv"
        abs_path = os.path.abspath(filename)

        fieldnames = [
            "elapsed_time_sec",
            "type",
            "vx",
            "vy",
            "vz",
            "altitude",
            "velocity_valid",
            "x",
            "y",
            "z",
            "roll",
            "pitch",
            "yaw",
            "fom",
            "time_of_validity",
            "raw_json",
        ]

        with open(abs_path, mode="w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()

            for pkt in self.received_data:
                row = {
                    "elapsed_time_sec": pkt.get("recv_elapsed_time", 0.0),
                    "type": pkt.get("type", ""),
                    "vx": pkt.get("vx", ""),
                    "vy": pkt.get("vy", ""),
                    "vz": pkt.get("vz", ""),
                    "altitude": pkt.get("altitude", ""),
                    "velocity_valid": pkt.get("velocity_valid", ""),
                    "x": pkt.get("x", ""),
                    "y": pkt.get("y", ""),
                    "z": pkt.get("z", ""),
                    "roll": pkt.get("roll", ""),
                    "pitch": pkt.get("pitch", ""),
                    "yaw": pkt.get("yaw", ""),
                    "fom": pkt.get("fom", ""),
                    "time_of_validity": pkt.get("time_of_validity", ""),
                    "raw_json": json.dumps(pkt, ensure_ascii=False),
                }
                writer.writerow(row)

        try:
            os.system(f'explorer /select,"{abs_path}"')
        except Exception:
            pass

        print(f"\n[CSV 存檔成功]: {abs_path}\n")
        return abs_path

    def handle_error(self, err_msg):
        self.is_running = False
        self.btn_start.config(state="normal")
        self.lbl_status.config(text="狀態: 發生連線錯誤", foreground="red")
        messagebox.showerror("連線錯誤", f"無法建立連線: {err_msg}")


if __name__ == "__main__":
    root = tk.Tk()
    app = DVLApp(root)
    root.mainloop()