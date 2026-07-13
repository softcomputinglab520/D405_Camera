import cv2
import time
import pyrealsense2 as rs
import numpy as np
import subprocess
# ... 其他原本的 import 與 logger 設定 ...
import logging
import os
import json
import sys
import multiprocessing
import socket

def load_config(config_path="config.json"):
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print(f"[ERROR] 無法讀取設定檔 {config_path}: {e}")
        return None

def setup_worker_logger(target_sn):
    """為每個子進程建立獨立的 Logger，避免多進程寫入同一個檔案發生衝突"""
    logger = logging.getLogger(f"Worker_{target_sn}")
    logger.setLevel(logging.INFO)
    
    # 清除預設的 handlers 避免重複輸出
    if logger.hasHandlers():
        logger.handlers.clear()
        
    formatter = logging.Formatter(f'[%(asctime)s] [{target_sn}] [%(levelname)s] %(message)s')
    
    # 每個鏡頭獨立一個 Log 檔
    file_handler = logging.FileHandler(f"stream_{target_sn}.log", encoding='utf-8')
    file_handler.setFormatter(formatter)
    
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    
    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    
    return logger

def wait_for_camera(target_sn, logger, retry_interval=5):
    """輪詢等待特定攝影機上線"""
    logger.info(f"等待攝影機 (SN: {target_sn}) 硬體上線...")
    
    # ⚠️ 關鍵：Context 必須在子進程內建立，不可從主進程傳遞
    ctx = rs.context() 
    
    while True:
        devices = ctx.query_devices()
        available_sns = [dev.get_info(rs.camera_info.serial_number) for dev in devices]
        
        if target_sn in available_sns:
            logger.info(f"✅ 成功偵測到攝影機 (SN: {target_sn})")
            return True
            
        logger.warning(f"未偵測到 SN: {target_sn}，{retry_interval} 秒後重試...")
        time.sleep(retry_interval)

def check_server_alive(server_ip, port=8554, timeout=3):
    """雷達探測：檢查 MediaMTX 伺服器是否可連線"""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect((server_ip, port))
        sock.close()
        return True
    except Exception:
        return False

def stream_worker(cam_config):
    target_sn = cam_config['target_sn']
    server_ip = cam_config['server_ip']
    # 假設 MediaMTX 開放的 RTSP 接收 port 為 8554
    rtsp_url = f"rtsp://{server_ip}:8554/cam_{target_sn}" 
    delay = cam_config.get('reconnect_delay', 5)
    
    logger = setup_worker_logger(target_sn)
    logger.info(f"啟動 RTSP 推流進程 -> 目標: {rtsp_url}")

    # 原始單一鏡頭解析度
    width, height, fps = 1280, 720, 30
    
    # ⚠️ 計算拼接後的最終解析度 (2x2 網格)
    final_width = width * 2
    final_height = height * 2

    while True: 
        wait_for_camera(target_sn, logger, retry_interval=delay)

        # ⚠️ 終極防禦：發車前先確認伺服器是否活著
        logger.info(f"正在偵測伺服器 {server_ip}:8554 網路狀態...")
        if not check_server_alive(server_ip, port=8554, timeout=3):
            logger.warning(f"❌ 伺服器無法連線，暫不啟動相機與推流，{delay} 秒後重試...")
            time.sleep(delay)
            continue # 直接跳回迴圈開頭，避免死鎖
        
        logger.info("✅ 伺服器連線正常，準備啟動 RealSense 與推流！")

        pipeline = rs.pipeline()
        rs_config = rs.config()
        rs_config.enable_device(target_sn)
        
        try:
            rs_config.enable_stream(rs.stream.color, width, height, rs.format.bgr8, fps)
            rs_config.enable_stream(rs.stream.infrared, 1, width, height, rs.format.y8, fps)
            rs_config.enable_stream(rs.stream.infrared, 2, width, height, rs.format.y8, fps)
            pipeline.start(rs_config)
        except RuntimeError as e:
            logger.error(f"相機啟動失敗: {e}")
            time.sleep(delay)
            continue 

        # 啟動 FFmpeg 推流管道 (Pipe)
        # 注意：這裡使用 libx264 進行軟體編碼，如果邊緣端有顯卡，可改為硬體編碼
        # command = [
        #     'ffmpeg',
        #     '-y', '-f', 'rawvideo',
        #     '-vcodec', 'rawvideo',
        #     '-pix_fmt', 'bgr24',
        #     '-s', f"{final_width}x{final_height}",
        #     '-r', str(fps),
        #     '-i', '-',
        #     '-c:v', 'libx264',
        #     '-preset', 'ultrafast',  # 極低延遲設定
        #     '-tune', 'zerolatency',  # 針對串流優化
        #     '-f', 'rtsp',
        #     rtsp_url
        # ]
        # 針對 Windows 原生環境與 Intel QSV 優化的 FFmpeg 指令
        # command = [
        #     'ffmpeg.exe',                    # 直接呼叫同目錄下的執行檔
        #     '-y', 
        #     '-f', 'rawvideo',
        #     '-vcodec', 'rawvideo',
        #     '-pix_fmt', 'bgr24',
        #     '-s', f"{final_width}x{final_height}",
        #     '-r', str(fps),
        #     '-i', '-',                       # 從 Python subprocess Pipe 讀取
        #     '-c:v', 'h264_qsv',              # 啟用 Intel 內顯硬體編碼
        #     '-preset', 'veryfast',           # 確保低延遲
        #     '-b:v', '4000k',                 # 限制位元率在 4Mbps
        #     '-f', 'rtsp',
        #     rtsp_url                         # 指向您的 MediaMTX 伺服器
        # ]

        command = [
            'ffmpeg.exe',                    # 直接呼叫同目錄下的執行檔
            '-y', 
            '-f', 'rawvideo',
            '-vcodec', 'rawvideo',
            '-pix_fmt', 'bgr24',
            '-s', f"{final_width}x{final_height}",
            '-r', str(fps),
            '-i', '-',                       # 從 Python subprocess Pipe 讀取
            '-c:v', 'h264_qsv',              # 啟用 Intel 內顯硬體編碼
#            '-c:v', 'copy',            # 影像原封不動寫入，零 CPU 消耗
#            '-c:a', 'copy',            # 聲音原封不動寫入
            '-preset', 'veryfast',           # 確保低延遲
            '-profile:v', 'baseline',  # Baseline 規範天生不包含 B-frame，對瀏覽器相容性最高 (也可以用 main)
            '-bf', '0',                # 強制 B-frame 數量為 0
            '-pkt_size', '1300',
            '-b:v', '2500k',                 # 限制位元率在 2.5Mbps
            '-maxrate', '2500k',
            # 2. 緩衝區設為碼率的 1.5 到 2 倍
            '-bufsize', '5000k',
            # 3. ⚠️ 加入嚴格 CBR 控制參數
            # '-nal-hrd', 'cbr',
            # 4. 強制每秒鐘一定要有一個 I-frame (以 30fps 為例)
            # 這樣就算真的發生意外破圖，也絕對會在 1 秒內自我修復，不會干擾 AI 太久
            '-g', '30',
            '-keyint_min', '30',
            '-rtsp_transport', 'tcp',
            '-rw_timeout', '5000000',  # ⚠️ 加入全域超時，卡住 5 秒就自我毀滅重啟
            '-f', 'rtsp',
            rtsp_url                         # 指向您的 MediaMTX 伺服器
        ]
        
        pipe = None
        try:
            pipe = subprocess.Popen(command, stdin=subprocess.PIPE)
            logger.info("✅ FFmpeg 推流管道建立成功！開始發送影像...")

            while True: 
                try:
                    frames = pipeline.wait_for_frames(timeout_ms=1000)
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

                # 影像拼接處理 (與您原本的邏輯相同)
                left_ir_3c = cv2.cvtColor(left_ir_image, cv2.COLOR_GRAY2BGR)
                right_ir_3c = cv2.cvtColor(right_ir_image, cv2.COLOR_GRAY2BGR)
                black_image = np.zeros_like(color_image)
                top_row = np.hstack((color_image, black_image))
                bottom_row = np.hstack((left_ir_3c, right_ir_3c))
                final_image = np.vstack((top_row, bottom_row))

                # 將處理好的影像轉換為位元組並寫入 FFmpeg 管道
                try:
                    pipe.stdin.write(final_image.tobytes())
                except Exception as e:
                    logger.warning(f"❌ FFmpeg 寫入失敗 (可能中繼站斷線): {e}")
                    break # 跳出內層迴圈，重新啟動流程

        except Exception as e:
             logger.error(f"發生未預期錯誤: {e}")

        finally:
            if pipe:
                pipe.terminate()
            try:
                pipeline.stop()
            except:
                pass
            logger.info(f"資源清理完畢，{delay} 秒後重新啟動流程...")
            time.sleep(delay)
            
if __name__ == '__main__':
    # Windows 系統下使用 multiprocessing 必須加上 freeze_support，否則打包 EXE 會無限開新視窗
    multiprocessing.freeze_support()
    
    print("[INFO] 邊緣端主控程式啟動...")
    config = load_config()
    
    if not config or 'cameras' not in config:
        print("[ERROR] 設定檔格式錯誤或無法載入，程式終止。")
        sys.exit(1)
        
    cameras = config['cameras']
    print(f"[INFO] 讀取到 {len(cameras)} 組攝影機設定，準備啟動子進程...")

    processes = []
    
    # 為設定檔中的每一個鏡頭啟動一個獨立的 Process
    for cam_cfg in cameras:
        # daemon=True 確保主程式被強制關閉時，子進程也會跟著關閉
        p = multiprocessing.Process(target=stream_worker, args=(cam_cfg,), daemon=True)
        p.start()
        processes.append(p)
        print(f"[INFO] 已啟動進程 (PID: {p.pid}) 負責處理鏡頭 SN: {cam_cfg['target_sn']}")

    # 主進程保持運行，並監控子進程狀態
    try:
        while True:
            time.sleep(1)
            # 可選：在這裡可以加入進程存活檢查，如果某個 Worker 死掉可以把它重啟
            # 但由於 Worker 內部有 while True 死迴圈，通常不需要
    except KeyboardInterrupt:
        print("\n[INFO] 接收到中斷訊號，正在關閉所有子進程...")
        for p in processes:
            p.terminate()
            p.join()
        print("[INFO] 所有進程已安全關閉。")
