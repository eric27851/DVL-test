import json
import socket
import threading
import time

DVL_IP = "192.168.194.95"
DVL_PORT = 16171


class DVLThreadManager:
    """DVL 背景持續監聽與數據管理器（支援官方歸零指令）"""

    def __init__(self, ip=DVL_IP, port=DVL_PORT):
        self.ip = ip
        self.port = port
        self.latest_packet = {}  # 存放當下最新一筆數據
        self.latest_ack = None  # 存放 DVL 對指令的回覆 ACK
        self.lock = threading.Lock()  # 線程鎖
        self.is_running = False
        self.thread = None
        self.client = None  # 保持對 socket 的引用以供傳送指令

    def start(self):
        """啟動背景監聽線程"""
        if not self.is_running:
            self.is_running = True
            self.thread = threading.Thread(
                target=self._recv_loop, daemon=True
            )
            self.thread.start()
            print(f"[DVL Manager] 背景線程已啟動，監聽 {self.ip}:{self.port}")

    def _recv_loop(self):
        """背景線程的主迴圈"""
        self.client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.client.settimeout(5.0)

        try:
            self.client.connect((self.ip, self.port))
            self.client.settimeout(1.0)
            buffer = ""

            while self.is_running:
                try:
                    raw_data = self.client.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break

                if not raw_data:
                    print("[DVL Manager] 連線中斷")
                    break

                buffer += raw_data.decode("utf-8", errors="ignore")

                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        pkt = json.loads(line)

                        with self.lock:
                            # 1. 如果是一般數據，更新最新封包
                            self.latest_packet = pkt

                            # 2. 如果收到 response，檢查是不是歸零指令的回覆 (ACK)
                            if pkt.get("type") == "response":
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
            print(f"[DVL Manager 錯誤] {e}")
        finally:
            if self.client:
                self.client.close()
            self.client = None
            print("[DVL Manager] Socket 已關閉")

    def reset_dead_reckoning(self, timeout=3.0):
        """【提供給主程式呼叫】向 DVL 發送官方 reset_dead_reckoning 指令，並等待 ACK

        :param timeout: 等待 DVL 回覆 ACK 的最長秒數
        :return: (is_success, message, ack_packet)
        """
        if not self.is_running or not self.client:
            return False, "DVL 未連線，無法發送指令", None

        # 發送前的準備
        with self.lock:
            self.latest_ack = None  # 清空舊的 ACK

        try:
            # 送出官方規定的 JSON 指令
            cmd_payload = json.dumps({"command": "reset_dead_reckoning"}) + "\n"
            self.client.sendall(cmd_payload.encode("utf-8"))
            print("[DVL Manager] 已送出 reset_dead_reckoning 指令")
        except Exception as e:
            return False, f"指令發送失敗: {e}", None

        # 等待背景 Thread 收到 ACK 回覆
        start_wait = time.time()
        while time.time() - start_wait < timeout:
            with self.lock:
                if self.latest_ack is not None:
                    ack = self.latest_ack
                    success = ack.get("success", True)  # 預設成功
                    if success:
                        return True, "位置歸零成功！(DVL 已確認)", ack
                    else:
                        err = ack.get("error_message", "未知錯誤")
                        return False, f"DVL 回報歸零失敗: {err}", ack

            time.sleep(0.05)  # 短暫休眠避開 busy wait

        return False, f"ACK 逾時：{timeout} 秒內未收到 DVL 確認回覆", None

    def get_latest_data(self):
        """瞬間回傳當下最新一筆資料"""
        with self.lock:
            return dict(self.latest_packet)

    def stop(self):
        """停止背景線程"""
        self.is_running = False