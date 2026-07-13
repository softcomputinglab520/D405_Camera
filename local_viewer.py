import cv2
import time
import threading
import pyrealsense2 as rs
import numpy as np
import tkinter as tk
from tkinter import ttk, messagebox
from PIL import Image, ImageTk
import logging
import os
import tempfile

# ==========================================
# 視覺主題設定 (科技感風格)
# ==========================================
BG_COLOR = "#0B132B"       # 深藍色背景
FG_COLOR = "#00E5FF"       # 青色文字
BTN_COLOR = "#FF9D00"      # 琥珀色按鈕
BTN_TEXT = "#000000"
LOG_BG = "#1C2541"         # Log 區塊背景
VIDEO_BG = "#050A1F"       # 影片佔位區背景

# ==========================================
# Log 處理器 (同時輸出到 UI 與 檔案)
# ==========================================
class TextHandler(logging.Handler):
    def __init__(self, text_widget):
        super().__init__()
        self.text_widget = text_widget

    def emit(self, record):
        msg = self.format(record)
        def append():
            self.text_widget.configure(state='normal')
            self.text_widget.insert(tk.END, msg + '\n')
            self.text_widget.configure(state='disabled')
            self.text_widget.yview(tk.END)
        self.text_widget.after(0, append)

# ==========================================
# 主程式 UI 與 邏輯
# ==========================================
class LocalViewerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("RealSense D405 Local Dashboard")
        # 放大視窗以容納影像與控制列
        self.root.geometry("1100x850")
        self.root.configure(bg=BG_COLOR)
        
        self.running = False
        self.pipeline = None
        self.current_sn = None
        self.lock_file_path = None
        self.selected_camera = tk.StringVar()
        self.devices_dict = {}
        
        # 存放最新一幀影像，供 UI 更新使用
        self.latest_frame = None

        self.setup_logging()
        self.setup_ui()
        self.scan_cameras()

        # 啟動 UI 影像更新迴圈
        self.update_video_ui()

        # 綁定視窗關閉事件
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

    def setup_logging(self):
        self.logger = logging.getLogger("ViewerApp")
        self.logger.setLevel(logging.INFO)
        formatter = logging.Formatter('[%(asctime)s] %(message)s', "%H:%M:%S")

        pid = os.getpid()
        log_filename = f"local_viewer_{pid}.log"
        file_handler = logging.FileHandler(log_filename, encoding='utf-8')
        file_handler.setFormatter(formatter)
        self.logger.addHandler(file_handler)

    def setup_ui(self):
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('TLabel', background=BG_COLOR, foreground=FG_COLOR, font=('Arial', 10, 'bold'))
        style.configure('TButton', background=BTN_COLOR, foreground=BTN_TEXT, font=('Arial', 10, 'bold'))
        style.map('TButton', background=[('active', '#FFB347')])

        # 頂部控制面板
        control_frame = tk.Frame(self.root, bg=BG_COLOR)
        control_frame.pack(pady=10, padx=20, fill=tk.X)

        ttk.Label(control_frame, text="可用鏡頭:").pack(side=tk.LEFT, padx=(0, 10))
        self.cam_combo = ttk.Combobox(control_frame, textvariable=self.selected_camera, state="readonly", width=35)
        self.cam_combo.pack(side=tk.LEFT, padx=10)
        self.cam_combo.bind("<<ComboboxSelected>>", self.check_camera_selection)

        self.btn_scan = ttk.Button(control_frame, text="重新掃描裝置", command=self.scan_cameras)
        self.btn_scan.pack(side=tk.LEFT, padx=10)

        self.btn_start = ttk.Button(control_frame, text="啟動畫面", command=self.toggle_stream)
        self.btn_start.pack(side=tk.LEFT, padx=10)

        # 中間影像顯示區
        video_frame = tk.Frame(self.root, bg=VIDEO_BG, bd=2, relief=tk.SUNKEN)
        video_frame.pack(pady=5, padx=20, fill=tk.BOTH, expand=True)
        
        self.video_label = tk.Label(video_frame, bg=VIDEO_BG, text="等待影像輸入...", fg=FG_COLOR, font=('Arial', 16))
        self.video_label.pack(expand=True, fill=tk.BOTH)

        # 底部 Log 顯示區
        log_frame = tk.Frame(self.root, bg=BG_COLOR)
        log_frame.pack(pady=10, padx=20, fill=tk.X)

        ttk.Label(log_frame, text="System Logs:").pack(anchor=tk.W)
        self.log_text = tk.Text(log_frame, bg=LOG_BG, fg=FG_COLOR, state='disabled', font=('Consolas', 9), height=8)
        self.log_text.pack(fill=tk.X)

        text_handler = TextHandler(self.log_text)
        text_handler.setFormatter(logging.Formatter('[%(asctime)s] %(message)s', "%H:%M:%S"))
        self.logger.addHandler(text_handler)

    def get_lock_file_path(self, sn):
        temp_dir = tempfile.gettempdir()
        return os.path.join(temp_dir, f"d405_local_{sn}.lock")

    def scan_cameras(self):
        self.logger.info("正在掃描 RealSense 裝置...")
        ctx = rs.context()
        devices = ctx.query_devices()
        
        combo_values = []
        self.devices_dict.clear()

        if len(devices) == 0:
            self.logger.warning("未偵測到任何 RealSense 裝置。")
            self.cam_combo['values'] = ["無可用裝置"]
            self.selected_camera.set("無可用裝置")
            return

        for dev in devices:
            sn = dev.get_info(rs.camera_info.serial_number)
            lock_path = self.get_lock_file_path(sn)
            
            if os.path.exists(lock_path):
                display_text = f"SN: {sn} [已佔用]"
                self.devices_dict[display_text] = {"sn": sn, "available": False}
            else:
                display_text = f"SN: {sn} [可用]"
                self.devices_dict[display_text] = {"sn": sn, "available": True}
            
            combo_values.append(display_text)

        self.cam_combo['values'] = combo_values
        if combo_values:
            self.selected_camera.set(combo_values[0])
            self.check_camera_selection(None)
        self.logger.info(f"掃描完成，共找到 {len(devices)} 台裝置。")

    def check_camera_selection(self, event):
        selection = self.selected_camera.get()
        if selection in self.devices_dict:
            if not self.devices_dict[selection]["available"]:
                messagebox.showwarning("裝置無法使用", "此鏡頭正被佔用，請選擇其他鏡頭。")
                self.selected_camera.set("")

    def toggle_stream(self):
        if not self.running:
            selection = self.selected_camera.get()
            if not selection or selection not in self.devices_dict or not self.devices_dict[selection]["available"]:
                messagebox.showerror("錯誤", "請先選擇一個可用的攝影機！")
                return

            self.current_sn = self.devices_dict[selection]["sn"]
            self.start_camera()
        else:
            self.stop_camera()

    def start_camera(self):
        self.lock_file_path = self.get_lock_file_path(self.current_sn)
        try:
            with open(self.lock_file_path, 'w') as f:
                f.write(str(os.getpid()))
        except Exception as e:
            self.logger.error(f"無法鎖定裝置: {e}")
            return

        self.pipeline = rs.pipeline()
        config = rs.config()
        config.enable_device(self.current_sn)

        width, height, fps = 1280, 720, 30

        try:
            # D405 彩色與紅外線設定
            config.enable_stream(rs.stream.color, width, height, rs.format.bgr8, fps)
            config.enable_stream(rs.stream.infrared, 1, width, height, rs.format.y8, fps)
            config.enable_stream(rs.stream.infrared, 2, width, height, rs.format.y8, fps)
            
            self.pipeline.start(config)
            self.logger.info(f"成功啟動相機 SN: {self.current_sn}")
        except RuntimeError as e:
            self.logger.error(f"相機啟動失敗: {e}")
            self.release_lock()
            return

        self.running = True
        self.btn_start.config(text="停止畫面")
        self.cam_combo.config(state='disabled')
        self.btn_scan.config(state='disabled')
        self.video_label.config(text="") 

        # 啟動影像擷取執行緒
        self.capture_thread = threading.Thread(target=self.capture_loop, daemon=True)
        self.capture_thread.start()

    def stop_camera(self):
        self.running = False
        self.logger.info("正在停止相機...")
        
        if self.pipeline:
            try:
                self.pipeline.stop()
            except Exception as e:
                self.logger.error(f"停止 pipeline 時發生錯誤: {e}")
            self.pipeline = None

        self.release_lock()

        self.btn_start.config(text="啟動畫面")
        self.cam_combo.config(state='readonly')
        self.btn_scan.config(state='normal')
        self.video_label.config(image='', text="等待影像輸入...")
        self.latest_frame = None
        
        self.scan_cameras()

    def release_lock(self):
        if self.lock_file_path and os.path.exists(self.lock_file_path):
            try:
                os.remove(self.lock_file_path)
            except Exception as e:
                self.logger.error(f"無法刪除鎖定檔: {e}")

    def capture_loop(self):
        """背景擷取影像，避免卡死 UI"""
        while self.running:
            try:
                frames = self.pipeline.wait_for_frames(timeout_ms=1000)
            except RuntimeError:
                continue

            color_frame = frames.get_color_frame()
            left_ir_frame = frames.get_infrared_frame(1)
            right_ir_frame = frames.get_infrared_frame(2)

            if not color_frame or not left_ir_frame or not right_ir_frame:
                continue

            color_image = np.asanyarray(color_frame.get_data())
            left_ir_image = np.asanyarray(left_ir_frame.get_data())
            right_ir_image = np.asanyarray(right_ir_frame.get_data())

            left_ir_3c = cv2.cvtColor(left_ir_image, cv2.COLOR_GRAY2BGR)
            right_ir_3c = cv2.cvtColor(right_ir_image, cv2.COLOR_GRAY2BGR)

            # 合併畫面 (上：彩色+黑邊，下：左右紅外線)
            black_image = np.zeros_like(color_image)
            top_row = np.hstack((color_image, black_image))
            bottom_row = np.hstack((left_ir_3c, right_ir_3c))
            final_image = np.vstack((top_row, bottom_row))

            # 將原始 2560x1440 縮小至適合 UI 顯示的尺寸 (例如 1024x576)
            display_img = cv2.resize(final_image, (1024, 576))
            
            # 將 BGR 轉換為 RGB 供 Pillow 顯示
            self.latest_frame = cv2.cvtColor(display_img, cv2.COLOR_BGR2RGB)

    def update_video_ui(self):
        """定時將最新一幀影像更新到 Tkinter 畫面上"""
        if self.running and self.latest_frame is not None:
            img_pil = Image.fromarray(self.latest_frame)
            img_tk = ImageTk.PhotoImage(image=img_pil)
            
            self.video_label.imgtk = img_tk
            self.video_label.configure(image=img_tk)

        # 每 30 毫秒呼叫一次自己 (約 33 FPS)
        self.root.after(30, self.update_video_ui)

    def on_closing(self):
        self.logger.info("正在關閉程式...")
        if self.running:
            self.stop_camera()
        self.root.destroy()

if __name__ == '__main__':
    root = tk.Tk()
    app = LocalViewerApp(root)
    root.mainloop()