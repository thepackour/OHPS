"""기준 영상과 제출 영상의 장면을 비교해, 같은 맵을 처음부터 끝까지 이어서 플레이했는지 본다.

시작 시점은 찾지 않는다. 기준 장면 전체를 제출 영상 위에서 0.1초씩 밀어 보고, 가장 많은 장면이 겹치는 곳에 맞춘다.
아래 값은 실제 영상과 일부러 자르거나 죽은 것처럼 만든 영상으로 시험해 정했다.
"""
import numpy as np

FPS = 10
STEP = 2  # 기준 장면의 간격(초)
WIDTH, HEIGHT = 32, 18
WINDOW = 5  # 장면 하나만으로는 헷갈리므로 연속한 다섯 장의 평균을 본다
SAME = .5  # 같은 장면으로 보는 유사도
MOVED = .12  # 다른 시점과 이만큼 더 비슷하면 잘리거나 이어 붙인 것으로 본다
END = .6  # 마지막 몇 초에 죽으면 다섯 장의 평균으로는 놓치므로, 마지막 두 장은 하나씩 본다
SLIP = 6  # 0.6초까지는 어긋나도 된다


def make_mask(boxes):
    """비교할 칸. 제목, 판정 막대, 아이콘, 키뷰어와 손캠처럼 영상마다 다른 자리는 뺀다"""
    mask = np.ones((HEIGHT, WIDTH), bool)
    mask[:3] = mask[13:] = False
    mask[10:, :9] = mask[10:, 25:] = False
    for box in boxes:
        x, y, width, height = (float(n) / 100 for n in box.split(','))
        mask[int(y * HEIGHT):int(np.ceil((y + height) * HEIGHT)), int(x * WIDTH):int(np.ceil((x + width) * WIDTH))] = False
    # 네모가 화면을 거의 다 덮으면 비교할 것이 없으므로 네모는 무시한다
    return mask if mask.sum() >= 60 else make_mask(())


def _features(frames, mask):
    """밝기와 대비가 달라도 비교할 수 있게, 장면마다 평균을 빼고 크기를 맞춘다"""
    cells = frames[:, mask].astype(np.float32)
    cells -= cells.mean(1, keepdims=True)
    cells = cells.reshape(len(cells), -1)
    return cells / np.maximum(np.linalg.norm(cells, axis=1, keepdims=True), 40)


def compare(reference, video, boxes=()):
    """reference는 플레이 시작부터 끝까지 STEP초마다, video는 1초에 FPS장인 장면 (장, 세로, 가로, 색).

    cover는 일치하는 구간의 비율, gaps는 다른 구간(제출 영상의 초), ended는 마지막까지 이어졌는지다.
    """
    mask = make_mask(boxes)
    same = _features(reference, mask) @ _features(video, mask).T
    count, length = same.shape
    times = np.arange(count) * STEP * FPS
    shifts = np.arange(-times[-1], length)
    scores = np.full((count, len(shifts)), -1, np.float32)
    for i, time in enumerate(times):
        inside = slice(times[-1] - time, times[-1] - time + length)
        scores[i, inside] = same[i]
    sums = np.cumsum(np.vstack([np.zeros((1, len(shifts)), np.float32), scores]), 0)
    windows = (sums[WINDOW:] - sums[:-WINDOW]) / WINDOW
    center = int(np.median(windows, 0).argmax())
    nearby = slice(max(0, center - SLIP), center + SLIP + 1)
    near = windows[:, nearby].max(1)
    best = windows.max(1)
    moved = (best - near > MOVED) & (best > SAME)
    bad = (near <= SAME) | moved
    bad[-1] |= scores[-2:, nearby].max(1).min() <= END

    # 통째로 다른 시점과 이어지는 구간은 끊긴 곳만 알려준다
    where = windows.argmax(1)
    def follows(i, j): return windows[i, max(0, where[j] - SLIP):where[j] + SLIP + 1].max() >= best[i] - MOVED
    joined = np.array([moved[i] and moved[i + 1] and (follows(i, i + 1) or follows(i + 1, i)) for i in range(len(bad) - 1)], bool)
    inside = moved & np.r_[True, joined] & np.r_[joined, True]

    gaps, start = [], int(shifts[center])
    for i in np.flatnonzero(bad & ~inside):
        first, last = (start + times[i]) / FPS, (start + times[i + WINDOW - 1]) / FPS
        if gaps and first <= gaps[-1][1]: gaps[-1][1] = last
        else: gaps.append([first, last])
    seconds = length / FPS
    return {'cover': round(1 - float(bad.mean()), 4), 'ended': not bad[-1], 'offset': start / FPS,
            'gaps': [[round(min(max(second, 0), seconds), 1) for second in gap] for gap in gaps]}
