"""키뷰어와 손캠이 같이 움직이는지, 그 시간 차이가 영상 내내 일정한지 본다.

키뷰어의 모양은 유저마다 달라서 키를 하나씩 찾지 않는다. 대신 손캠의 움직임만 보고 키뷰어의 변화를 맞히는 계산을 영상마다 새로 배운다.
맞힐 수 없으면 서로 상관없는 화면이고, 어떤 구간만 시간을 밀어야 잘 맞으면 그 구간의 싱크가 다른 것이다.
"""
import numpy as np

from main.checker.frames import Unreadable, read_boxes

FPS = 60
SMOOTH = FPS * 3 // 4  # 앞뒤로 이만큼의 평균을 빼서, 조명이나 배경처럼 천천히 바뀌는 것은 무시한다
CLIP = 60
KEY_PARTS, HAND_PARTS = 8, 40  # 화면의 변화를 이만큼의 성분으로 줄여서 본다
MAX_DELAY = FPS  # 키뷰어와 손캠의 차이는 1초까지 찾는다
RIDGE = 300
TRUSTED = .25  # 이보다 못 맞히는 성분은 쓰지 않는다
WINDOW = 20 * FPS
SHORTEST = 45 * FPS  # 이보다 짧으면 앞뒤를 나눠 볼 수 없다
MOVED = .06  # 시간을 밀었을 때 이만큼 더 잘 맞으면 싱크가 다른 구간으로 본다
CLEAR = .2  # 이보다 못 맞히는 구간으로는 판단하지 않는다
BLOCK = 2048


def _steady(frames, start, end):
    """start부터 end까지의 장면에서 앞뒤 평균을 뺀 것"""
    first, last = max(0, start - SMOOTH), min(len(frames), end + SMOOTH + 1)
    cells = frames[first:last].reshape(last - first, -1).astype(np.float32)
    sums = np.vstack([np.zeros((1, cells.shape[1])), np.cumsum(cells, 0, dtype=np.float64)])
    at = np.arange(start, end)
    low, high = np.maximum(at - SMOOTH, 0) - first, np.minimum(at + SMOOTH + 1, len(frames)) - first
    return np.clip(cells[at - first] - ((sums[high] - sums[low]) / (high - low)[:, None]).astype(np.float32), -CLIP, CLIP)


def _parts(frames, count, used):
    """장면마다 가장 크게 바뀌는 성분 count개. 메모리를 아끼려고 나눠서 계산한다"""
    blocks = [(start, min(start + BLOCK, len(frames))) for start in range(0, len(frames), BLOCK)]
    total = 0
    for start, end in blocks:
        cells = _steady(frames, start, end)[max(0, used[0] - start):max(0, used[-1] + 1 - start)]
        total = total + cells.T @ cells
    basis = np.linalg.eigh(total)[1][:, ::-1][:, :count].astype(np.float32)
    parts = np.vstack([_steady(frames, start, end) @ basis for start, end in blocks])
    return parts / (parts[used].std(0) + 1e-3)


class _Matcher:
    """손캠의 성분으로 키뷰어의 성분을 맞힌다"""
    def __init__(self, keys, hands):
        self.count = len(keys)
        self.used = np.arange(int(self.count * .06), int(self.count * .94))  # 시작 화면과 결과 화면은 뺀다
        self.keys = _parts(keys, KEY_PARTS, self.used)
        parts = _parts(hands, HAND_PARTS, self.used)
        self.hands = np.hstack([parts, np.roll(parts, -3, 0) - np.roll(parts, 3, 0)])

    def _hands_at(self, times, delay): return self.hands[np.clip(times + delay, 0, self.count - 1)]

    def learn(self, times, delay):
        hands = self._hands_at(times, delay)
        return np.linalg.solve(hands.T @ hands + RIDGE * np.eye(hands.shape[1], dtype=np.float32), hands.T @ self.keys[times])

    def score(self, times, delay, learned):
        """성분마다 맞힌 값과 실제 값의 상관"""
        guess, real = self._hands_at(times, delay) @ learned, self.keys[times]
        guess, real = guess - guess.mean(0), real - real.mean(0)
        return (guess * real).sum(0) / np.sqrt((guess ** 2).sum(0) * (real ** 2).sum(0) + 1e-6)

    def check(self, times, delay):
        """다섯으로 나눠, 배우지 않은 부분을 얼마나 맞히는지"""
        folds = np.array_split(times, 5)
        return np.mean([self.score(fold, delay, self.learn(np.concatenate([other for other in folds if other is not fold]), delay))
                        for fold in folds], 0)

    def find_delay(self, times):
        scores = {delay: self.check(times, delay) for delay in range(-MAX_DELAY, MAX_DELAY + 1, 4)}
        best = max(scores, key=lambda delay: scores[delay].max())
        for delay in range(best - 3, best + 4): scores.setdefault(delay, self.check(times, delay))
        best = max(scores, key=lambda delay: scores[delay].max())
        return best, scores[best]

    def find_moved(self, parts):
        """시간 차이가 나머지와 다른 구간 [(시작, 끝)] (장면 번호). parts는 (배울 장면, 시간 차이, 성분별 점수)"""
        starts = np.arange(self.used[0], self.used[-1] - WINDOW + 1, WINDOW // 2)
        tries = np.arange(-MAX_DELAY, MAX_DELAY + 1)
        near = abs(tries) <= 1
        views = []
        for part, delay, scores in parts:
            if scores.max() < TRUSTED: continue
            weights = np.where(scores >= TRUSTED, scores, 0) ** 2
            weights /= weights.sum()
            learned = self.learn(part, delay)
            found = np.array([[self.score(np.arange(start, start + WINDOW), delay + move, learned) @ weights for move in tries] for start in starts])
            clear = found.max(1) > CLEAR
            views.append((tries[found.argmax(1)], clear, clear & (found[:, ~near].max(1) - found[:, near].max(1) > MOVED)))
        for i, (moves, _, moved) in enumerate(views):
            amount = np.median(moves[moved]) if moved.any() else 0
            if not amount: continue
            # 한쪽에서만 밀려 보이면 우연이다. 다른 쪽에서도 그 구간이 나머지보다 같은 방향으로 밀려 있어야 한다
            agreed = {}
            for j, (other, clear, _) in enumerate(views):
                there, rest = other[clear & moved], other[clear & ~moved]
                if j != i and len(there) and len(rest): agreed[j] = (np.median(there) - np.median(rest)) / amount
            # 가운데에는 바뀌기 전과 후가 섞여 있을 수 있으므로, 앞과 뒤가 서로 맞으면 반대로만 밀려 있지 않으면 된다
            least = {j: 0 if i != 1 and j == 1 and 2 - i in agreed else .4 for j in agreed}
            if agreed and all(agreed[j] >= least[j] for j in agreed): return [(start, start + WINDOW) for start in starts[moved]]
        return []


def hide_overlap(frames, boxes):
    """유저가 표시한 두 네모가 겹치면 같은 화면끼리 비교하게 되므로, 겹친 곳을 가린다"""
    boxes = [[float(n) for n in box.split(',')] for box in boxes]
    low = [max(box[i] for box in boxes) for i in (0, 1)]
    high = [min(box[i] + box[i + 2] for box in boxes) for i in (0, 1)]
    if low[0] >= high[0] or low[1] >= high[1]: return
    covered = [(high[0] - low[0]) * (high[1] - low[1]) / (box[2] * box[3]) for box in boxes]
    for video, box, mine, other in zip(frames, boxes, covered, covered[::-1]):
        # 작은 네모가 큰 네모 안에 들어 있으면 큰 쪽만 가린다
        if mine <= .5 or other > .5:
            edges = [((low[i] - box[i]) / box[i + 2] * size, (high[i] - box[i]) / box[i + 2] * size) for i, size in ((1, video.shape[1]), (0, video.shape[2]))]
            video[(slice(None), *(slice(int(start), int(np.ceil(end))) for start, end in edges))] = 0


def check_sync(path, keyviewer, handcam):
    """{'match': 손캠으로 키뷰어를 맞힌 정도 (0~1), 'moved': 싱크가 다른 구간(초)}"""
    boxes = (keyviewer, handcam)
    frames = read_boxes(path, boxes, FPS)
    hide_overlap(frames, boxes)
    return compare_motion(*frames)


def compare_motion(keys, hands):
    if len(keys) < SHORTEST: raise Unreadable('너무 짧은 영상')
    matcher = _Matcher(keys, hands)
    # 중간에 싱크가 바뀌면 전체에서 한 번에 배울 수 없으므로, 앞, 가운데, 뒤에서 따로 배운다
    size, middle = int(len(matcher.used) * .3), int(len(matcher.used) * .35)
    parts = [(part, *matcher.find_delay(part)) for part in (matcher.used[:size], matcher.used[middle:middle + size], matcher.used[-size:])]
    # 가운데는 바뀐 곳이 섞여 있을 수 있으므로 앞과 뒤만 본다
    match = min(float(parts[i][2].max()) for i in (0, 2))
    result = {'match': round(max(0, match), 3), 'moved': []}
    if match < TRUSTED: return result
    for start, end in matcher.find_moved(parts):
        start, end = round(float(start) / FPS, 1), round(float(end) / FPS, 1)
        if result['moved'] and start <= result['moved'][-1][1]: result['moved'][-1][1] = end
        else: result['moved'].append([start, end])
    return result
