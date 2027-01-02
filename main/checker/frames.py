"""영상 파일에서 비교에 쓸 작은 장면만 뽑는다"""
import subprocess
import threading
from contextlib import contextmanager

import imageio_ffmpeg
import numpy as np

from main.checker.compare import FPS, HEIGHT, WIDTH

MAX_SECONDS = 15 * 60  # 이보다 뒤는 보지 않는다
TIMEOUT = 20 * 60  # 읽는 데 이보다 오래 걸리면 그만둔다


class Unreadable(Exception):
    """영상을 읽지 못함"""


@contextmanager
def _ffmpeg(path, filters, output, options=()):
    """영상을 읽는 ffmpeg의 출력. 끝까지 읽지 못하는 영상이면 Unreadable"""
    # 유저가 올린 파일이 다른 파일이나 주소를 열지 못하게 한다
    command = [imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-nostdin', '-protocol_whitelist', 'file,pipe', '-threads', '1', *options,
               '-t', str(MAX_SECONDS), '-i', f'file:{path}', '-map', '0:v:0', '-threads', '1', '-vf', filters, *output, '-']
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        timer = threading.Timer(TIMEOUT, process.kill)
        timer.start()
        try: yield process.stdout
        except BaseException:
            process.kill()
            raise
        finally: timer.cancel()
        if process.wait() != 0: raise Unreadable(path)


def read_frames(path):
    """1초에 FPS장인 장면 (장, 세로, 가로, 색)"""
    filters = f'fps={FPS},scale={WIDTH}:{HEIGHT}:flags=area:force_original_aspect_ratio=decrease,pad={WIDTH}:{HEIGHT}:-1:-1'
    with _ffmpeg(path, filters, ('-pix_fmt', 'bgr24', '-f', 'rawvideo')) as output: raw = output.read()
    size = HEIGHT * WIDTH * 3
    if len(raw) < size: raise Unreadable(path)
    return np.frombuffer(raw[:len(raw) // size * size], np.uint8).reshape(-1, HEIGHT, WIDTH, 3)


def read_box(path, box, height, seconds, every_frame=False):
    """영상에서 네모(왼쪽, 위, 너비, 높이, 0~1)만 잘라 height 높이로 맞춘 그림 (세로, 가로, RGB)을 seconds초 이상 간격으로 하나씩 준다.

    키프레임만 읽어서 빠르다. 키프레임이 적은 영상은 every_frame으로 모두 읽는다.
    """
    x, y, w, h = box
    filters = (f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{seconds})',crop=iw*{w}:ih*{h}:iw*{x}:ih*{y}:exact=1,"
               f"scale='min({height * 4},max(2,round({height}*iw/ih)))':{height}:flags=bicubic")
    with _ffmpeg(path, filters, ('-fps_mode', 'passthrough', '-c:v', 'ppm', '-f', 'image2pipe'), () if every_frame else ('-skip_frame', 'nokey')) as output:
        while output.readline():  # PPM: P6, 너비 높이, 최댓값, 픽셀
            width, rows = map(int, output.readline().split())
            output.readline()
            raw = output.read(width * rows * 3)
            if len(raw) < width * rows * 3: raise Unreadable(path)
            yield np.frombuffer(raw, np.uint8).reshape(rows, width, 3)
