"""把筆電鏡頭變成 MJPEG 網路串流（跟 DroidCam 一樣的格式）
網址：http://127.0.0.1:4747/video
需要：pip install opencv-python
"""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2

CAMERA_INDEX = 0   # 有外接鏡頭時可改成 1
PORT = 4747
# 遠端模式要經過 SSH＋VPN，上傳頻寬有限，畫面太大會越積越慢。
# 640x360、畫質 55、每秒 6 張，約 100 KB/s，上傳只有 1～2 Mbps 也跑得動。網路好的話可以調高。
SEND_WIDTH = 640
SEND_HEIGHT = 360
JPEG_QUALITY = 55
FPS = 6

cap = cv2.VideoCapture(CAMERA_INDEX, cv2.CAP_DSHOW)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
if not cap.isOpened():
    raise SystemExit("打不開鏡頭：確認沒有其他程式（Teams、Zoom、相機 App）正在使用")

latest = None
lock = threading.Lock()


def grab_frames():
    global latest
    while True:
        ok, frame = cap.read()
        if not ok:
            time.sleep(0.05)
            continue
        if frame.shape[1] != SEND_WIDTH:
            frame = cv2.resize(frame, (SEND_WIDTH, SEND_HEIGHT), interpolation=cv2.INTER_AREA)
        ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if ok:
            with lock:
                latest = jpg.tobytes()


class StreamHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if not self.path.startswith("/video"):
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()
        try:
            while True:
                with lock:
                    data = latest
                if data:
                    self.wfile.write(
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(data)).encode()
                        + b"\r\n\r\n" + data + b"\r\n"
                    )
                time.sleep(1 / FPS)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def log_message(self, *args):
        pass


threading.Thread(target=grab_frames, daemon=True).start()
print(f"鏡頭串流已啟動：http://127.0.0.1:{PORT}/video （按 Ctrl+C 結束）")
ThreadingHTTPServer(("127.0.0.1", PORT), StreamHandler).serve_forever()
