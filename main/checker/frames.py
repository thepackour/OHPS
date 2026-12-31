"""영상 파일에서 비교에 쓸 작은 장면만 뽑는다"""
import subprocess
import threading

import imageio_ffmpeg
import numpy as np

from main.checker.compare import FPS, HEIGHT, WIDTH

MAX_SECONDS = 15 * 60  # 이보다 뒤는 보지 않는다
TIMEOUT = 20 * 60  # 읽는 데 이보다 오래 걸리면 그만둔다


class Unreadable(Exception):
    """영상을 읽지 못함"""


def read_frames(path):
    """1초에 FPS장인 장면 (장, 세로, 가로, 색)"""
    # 유저가 올린 파일이 다른 파일이나 주소를 열지 못하게 한다
    command = [imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-nostdin', '-protocol_whitelist', 'file,pipe', '-threads', '1',
               '-t', str(MAX_SECONDS), '-i', f'file:{path}', '-map', '0:v:0', '-threads', '1',
               '-vf', f'fps={FPS},scale={WIDTH}:{HEIGHT}:flags=area:force_original_aspect_ratio=decrease,pad={WIDTH}:{HEIGHT}:-1:-1',
               '-pix_fmt', 'bgr24', '-f', 'rawvideo', '-']
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        timer = threading.Timer(TIMEOUT, process.kill)
        timer.start()
        try: raw = process.stdout.read()
        finally: timer.cancel()
        if process.wait() != 0: raise Unreadable(path)
    size = HEIGHT * WIDTH * 3
    if len(raw) < size: raise Unreadable(path)
    return np.frombuffer(raw[:len(raw) // size * size], np.uint8).reshape(-1, HEIGHT, WIDTH, 3)
