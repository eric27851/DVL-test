import json
import socket
import threading
import time

DVL_IP = "192.168.194.95"
DVL_PORT = 16171


class DVLThreadManager:
    """DVL 背景連線管理器 (支援手動連線/斷開與容錯解析)"""

    def __init__(self, ip=DVL_IP, port=DVL_PORT):
        self.ip = ip
        self.port = port

        # 數據緩衝區
        self.latest_packet = {}
        self.latest_vel = {}
        self.latest_pos = {}
        self.latest_att = {}
        self.latest_ack = None

        self.lock = threading.Lock()
        self.is_running = False
        self.is_connected = False  # 連線狀態標記
        self.thread = None
        self.client = None
        self.last_error_msg = ""

    def connect(self):
        """【手動連線】啟動背景監聽線程"""
        if not self.is_running:
            self.is_running = True
            self.thread = threading.Thread(
                target=self._recv_loop, daemon=True
            )
            self.thread.start()

    def disconnect(self):
        """【手動斷開連線】"""
        self.is_running = False
        self.is_connected = False
        if self.client:
            try:
                self.client.close()
            except Exception:
                pass
            self.client = None

    def _recv_loop(self):
        """背景線程主迴圈"""
        self.client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.client.settimeout(3.0)

        try:
            self.client.connect((self.ip, self.port))
            self.client.settimeout(1.0)
            self.is_connected = True
            self.last_error_msg = ""
            buffer = ""

            while self.is_running:
                try:
                    raw_data = self.client.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break

                if not raw_data:
                    break

                buffer += raw_data.decode("utf-8", errors="ignore")

                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        pkt = json.loads(line)
                        ptype = pkt.get("type")

                        with self.lock:
                            self.latest_packet = pkt

                            # 1. 解析速度 (Velocity)
                            if ptype == "velocity" or "vx" in pkt:
                                self.latest_vel = {
                                    "vx": pkt.get("vx", 0.0),
                                    "vy": pkt.get("vy", 0.0),
                                    "vz": pkt.get("vz", 0.0),
                                    "altitude": pkt.get("altitude", 0.0),
                                    "fom": pkt.get("fom", 0.0),
                                    "time": time.time(),
                                }

                            # 2. 解析位置與姿態 (Position & Attitude)
                            if (
                                ptype == "position_local"
                                or "x" in pkt
                                or "roll" in pkt
                            ):
                                if "x" in pkt:
                                    self.latest_pos = {
                                        "x": pkt.get("x", 0.0),
                                        "y": pkt.get("y", 0.0),
                                        "z": pkt.get("z", 0.0),
                                        "std": pkt.get("std", 0.0),
                                        "time": time.time(),
                                    }

                                if "roll" in pkt or "pitch" in pkt:
                                    self.latest_att = {
                                        "roll": pkt.get("roll", 0.0),
                                        "pitch": pkt.get("pitch", 0.0),
                                        "yaw": pkt.get("yaw", 0.0),
                                        "time": time.time(),
                                    }

                            # 3. ACK 回覆
                            if ptype == "response":
                                cmd_name = (
                                    pkt.get("response_to")
                                    or pkt.get("command")
                                    or ""
                                )
                                if "reset_dead_reckoning" in str(cmd_name):
                                    self.latest_ack = pkt

                    except json.JSONDecodeError:
                        continue

        except Exception as e:
            self.last_error_msg = str(e)
            print(f"[DVL Manager 連線錯誤] {e}")
        finally:
            self.is_connected = False
            self.is_running = False
            if self.client:
                try:
                    self.client.close()
                except Exception:
                    pass
                self.client = None

    # ---- 讀取介面 ----
    def get_velocity(self):
        with self.lock:
            return dict(self.latest_vel)

    def get_position(self):
        with self.lock:
            return dict(self.latest_pos)

    def get_attitude(self):
        with self.lock:
            return dict(self.latest_att)

    def reset_dead_reckoning(self, timeout=3.0):
        if not self.is_connected or not self.client:
            return False, "DVL 未連線，無法發送指令", None

        with self.lock:
            self.latest_ack = None

        try:
            cmd_payload = (
                json.dumps({"command": "reset_dead_reckoning"}) + "\n"
            )
            self.client.sendall(cmd_payload.encode("utf-8"))
        except Exception as e:
            return False, f"指令發送失敗: {e}", None

        start_wait = time.time()
        while time.time() - start_wait < timeout:
            with self.lock:
                if self.latest_ack is not None:
                    ack = self.latest_ack
                    success = ack.get("success", True)
                    if success:
                        return True, "位置歸零成功！(DVL 已確認)", ack
                    else:
                        err = ack.get("error_message", "未知錯誤")
                        return False, f"DVL 回報歸零失敗: {err}", ack

            time.sleep(0.05)

        return False, f"ACK 逾時：{timeout} 秒內未收到 DVL 確認回覆", None