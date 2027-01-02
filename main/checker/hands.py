"""유저가 표시한 손캠 안에 사람 손이 보이는지 본다.

MediaPipe의 손 인식 모델 두 개를 쓴다. 먼저 손바닥을 찾고, 찾은 곳을 돌려 잘라 정말 손인지 다시 확인한다.
mediapipe 패키지는 OpenCV와 그래픽 라이브러리까지 필요해서, 모델을 실행하는 부분만 쓰고 앞뒤 계산은 여기서 한다.
"""
import os

import numpy as np
from ai_edge_litert.interpreter import Interpreter

from main.checker.frames import Unreadable, read_box

HEIGHT = 384  # 손캠을 이 높이로 맞춘 그림을 받는다
MARGIN = 96
TILE = HEIGHT + 2 * MARGIN
TILES = 4
WIDER = .2
SECONDS = 3  # 이 간격으로 장면을 본다
ENOUGH = 10  # 키프레임이 이보다 적으면 영상을 모두 읽는다
PALM_SIZE, HAND_SIZE = 192, 224  # 모델이 받는 그림의 크기
PALM = .1  # 손바닥은 넉넉히 찾고
HAND = .8  # 손인지는 엄격하게 본다. 낮추면 나무나 타일을 손으로 볼 때가 있다
MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models')


def _make_anchors():
    """손바닥 모델의 출력 2016개가 각각 맡는 위치(0~1)"""
    anchors = []
    for cells, count in ((24, 2), (12, 6)):
        y, x = np.mgrid[:cells, :cells]
        centers = np.stack([x, y], -1).reshape(-1, 2)
        anchors.append(np.repeat((centers + .5) / cells, count, 0))
    return np.concatenate(anchors).astype(np.float32)


class HandFinder:
    def __init__(self):
        self.palm, self.hand = (Interpreter(os.path.join(MODELS, name), num_threads=1)
                                for name in ('hand_detector.tflite', 'hand_landmarks_detector.tflite'))
        for model in (self.palm, self.hand): model.allocate_tensors()
        self.anchors = _make_anchors()

    @staticmethod
    def _run(model, image):
        model.set_tensor(model.get_input_details()[0]['index'], image[None].astype(np.float32))
        model.invoke()
        return [model.get_tensor(output['index'])[0] for output in model.get_output_details()]

    def _find_palms(self, tile):
        """점수가 높은 손바닥 두 개까지 [중심, 크기, 손목, 가운뎃손가락 뿌리] (0~1)"""
        step = TILE // PALM_SIZE
        small = tile.reshape(PALM_SIZE, step, PALM_SIZE, step, 3).mean((1, 3)) / 255
        boxes, scores = self._run(self.palm, small)
        scores = 1 / (1 + np.exp(-np.clip(scores[:, 0], -100, 100)))
        found = []
        for i in np.argsort(-scores)[:30]:
            if scores[i] < PALM or len(found) == 2: break
            box = boxes[i] / PALM_SIZE
            center, size = box[:2] + self.anchors[i], box[2]
            if any(np.abs(center - other[0]).max() < max(size, other[1]) / 2 for other in found): continue
            found.append((center, size, box[4:6] + self.anchors[i], box[8:10] + self.anchors[i]))
        return found

    def _is_hand(self, tile, palm):
        """손바닥을 똑바로 세우고 손가락까지 들어오게 넓혀서 다시 본다"""
        center, size, wrist, finger = (value * TILE for value in palm)
        up = (finger - wrist) / max(np.linalg.norm(finger - wrist), 1e-6)
        right = np.array([-up[1], up[0]])
        center = center + up * size * .5
        steps = ((np.arange(HAND_SIZE) + .5) / HAND_SIZE - .5) * size * 2.6
        points = center + steps[None, :, None] * right - steps[:, None, None] * up
        return float(self._run(self.hand, _sample(tile, points) / 255)[1][0])

    def see(self, image):
        """손캠 그림 (HEIGHT, 너비, RGB)에 손이 보일 가능성"""
        # 손캠은 손목이 잘려 있을 때가 많아서, 가장자리 색을 늘려 붙여야 잘 찾는다
        width = image.shape[1]
        image = np.pad(image, ((MARGIN, MARGIN), (MARGIN, max(MARGIN, TILE - width - MARGIN)), (0, 0)), 'edge')
        best = 0
        for x in sorted({int(x) for x in np.linspace(0, image.shape[1] - TILE, TILES)}):
            tile = image[:, x:x + TILE]
            for palm in self._find_palms(tile):
                best = max(best, self._is_hand(tile, palm))
                if best >= HAND: return best
        return best


def _sample(image, points):
    """소수 위치의 색. 그림 밖은 검은색"""
    points = points - .5
    corner = np.floor(points).astype(int)
    part = points - corner
    result = np.zeros((*points.shape[:2], 3), np.float32)
    for dx in (0, 1):
        for dy in (0, 1):
            x, y = corner[..., 0] + dx, corner[..., 1] + dy
            inside = (x >= 0) & (y >= 0) & (x < image.shape[1]) & (y < image.shape[0])
            weight = abs(1 - dx - part[..., 0]) * abs(1 - dy - part[..., 1]) * inside
            result += image[np.clip(y, 0, image.shape[0] - 1), np.clip(x, 0, image.shape[1] - 1)] * weight[..., None]
    return result


def hand_ratio(path, box):
    """손캠에서 손이 보인 장면의 비율 (0~1). box는 유저가 표시한 '왼쪽,위,너비,높이'(%)"""
    # 네모를 조금 작거나 비뚤게 그리면 손이 잘리므로 넓혀서 본다
    x, y, width, height = (float(n) / 100 for n in box.split(','))
    left, top = max(0, x - width * WIDER), max(0, y - height * WIDER)
    box = left, top, min(1, x + width * (1 + WIDER)) - left, min(1, y + height * (1 + WIDER)) - top
    finder = HandFinder()
    for every_frame in (False, True):
        seen = [finder.see(image) >= HAND for image in read_box(path, box, HEIGHT, SECONDS, every_frame)]
        if len(seen) >= ENOUGH: break
    if not seen: raise Unreadable(path)
    return round(sum(seen) / len(seen), 4)
