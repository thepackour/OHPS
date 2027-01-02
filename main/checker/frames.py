"""영상 파일에서 비교에 쓸 작은 장면만 뽑는다"""
import subprocess
import threading
from contextlib import contextmanager

import imageio_ffmpeg
import numpy as np

from main.checker.compare import FPS, HEIGHT, WIDTH

MAX_SECONDS = 15 * 60  # 이보다 뒤는 보지 않는다
MAX_CELLS = 700  # 네모 하나를 이보다 많은 칸으로 나누지 않는다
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


def read_boxes(path, boxes, fps):
    """영상에서 네모('왼쪽,위,너비,높이', %)마다 밝기만 작게 줄인 장면 (장, 세로, 가로)"""
    sizes, filters = [], []
    for i, box in enumerate(boxes):
        x, y, w, h = (float(n) / 100 for n in box.split(','))
        small = min(1, (MAX_CELLS / (w * 160 * h * 90)) ** .5)
        sizes.append((max(2, round(w * 160 * small)), max(2, round(h * 90 * small))))
        filters.append(f'[a{i}]crop=iw*{w}:ih*{h}:iw*{x}:ih*{y}:exact=1,scale={sizes[i][0]}:{sizes[i][1]}:flags=area')
    width = max(w for w, h in sizes)
    graph = f'fps={fps},format=gray,split={len(boxes)}' + ''.join(f'[a{i}]' for i in range(len(boxes))) + ';'
    graph += ''.join(f'{text},pad={width}:{sizes[i][1]}[b{i}];' for i, text in enumerate(filters))
    graph += ''.join(f'[b{i}]' for i in range(len(boxes))) + f'vstack=inputs={len(boxes)}'
    raw = bytearray()
    with _ffmpeg(path, graph, ('-pix_fmt', 'gray', '-f', 'rawvideo')) as output:
        while part := output.read(1 << 20): raw += part  # 긴 영상은 커서 한 번도 복사하지 않는다
    height = sum(h for w, h in sizes)
    if len(raw) < width * height: raise Unreadable(path)
    frames = np.frombuffer(raw, np.uint8, len(raw) // (width * height) * width * height).reshape(-1, height, width)
    tops = np.cumsum([0] + [h for w, h in sizes])
    return [frames[:, top:top + h, :w] for top, (w, h) in zip(tops, sizes)]
