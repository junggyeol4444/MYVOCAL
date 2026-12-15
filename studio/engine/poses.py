"""뮤비 그림용 자세(포즈) 목록 — OpenPose 18점(COCO) 형식.

캐릭터 그림을 여러 자세로 다시 그릴 때 ControlNet(openpose)에 넣을 뼈대 그림을 만듭니다.
좌표는 화면 기준(x 오른쪽, y 아래)이고, 키 1.0 인 사람이 화면을 보고 서 있는 것을 기준으로 적었습니다.
OpenPose 의 '오른쪽(R)'은 그려진 사람의 오른쪽이라 화면에서는 왼쪽(x 가 작은 쪽)입니다.

점 번호: 0 코, 1 목, 2 오른어깨, 3 오른팔꿈치, 4 오른손목, 5 왼어깨, 6 왼팔꿈치, 7 왼손목,
        8 오른엉덩이, 9 오른무릎, 10 오른발목, 11 왼엉덩이, 12 왼무릎, 13 왼발목, 14 오른눈, 15 왼눈, 16 오른귀, 17 왼귀
"""
import copy

# 이어 그릴 뼈 (0부터 센 번호) — controlnet_aux 의 draw_bodypose 와 같은 순서
LIMBS = [(1, 2), (1, 5), (2, 3), (3, 4), (5, 6), (6, 7), (1, 8), (8, 9), (9, 10), (1, 11), (11, 12), (12, 13),
         (1, 0), (0, 14), (14, 16), (0, 15), (15, 17)]
COLORS = [(255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0), (170, 255, 0), (85, 255, 0), (0, 255, 0),
          (0, 255, 85), (0, 255, 170), (0, 255, 255), (0, 170, 255), (0, 85, 255), (0, 0, 255), (85, 0, 255),
          (170, 0, 255), (255, 0, 255), (255, 0, 170), (255, 0, 85)]

# 정면으로 선 자세 (머리 꼭대기 y=0, 발 y=1.0, 가운데 x=0)
STAND = [
    (0.0, 0.08),                                  # 0 코
    (0.0, 0.17),                                  # 1 목
    (-0.11, 0.18), (-0.13, 0.33), (-0.14, 0.47),  # 2~4 오른팔 (화면 왼쪽)
    (0.11, 0.18), (0.13, 0.33), (0.14, 0.47),     # 5~7 왼팔
    (-0.06, 0.50), (-0.065, 0.74), (-0.07, 0.97),  # 8~10 오른다리
    (0.06, 0.50), (0.065, 0.74), (0.07, 0.97),    # 11~13 왼다리
    (-0.025, 0.06), (0.025, 0.06),                # 14, 15 눈
    (-0.05, 0.075), (0.05, 0.075),                # 16, 17 귀
]


def _pose(changes, base=STAND):
    pts = list(base)
    for i, v in changes.items():
        pts[i] = v
    return pts


POSES = {
    'stand': ('정면으로 서기', 'standing, front view', _pose({})),
    'sing_mic': ('마이크 들고 노래', 'singing, holding microphone, open mouth',
                 _pose({3: (-0.12, 0.28), 4: (-0.03, 0.12)})),
    'arms_open': ('두 팔 벌리기', 'arms spread wide, outstretched arms',
                  _pose({3: (-0.26, 0.22), 4: (-0.40, 0.20), 6: (0.26, 0.22), 7: (0.40, 0.20)})),
    'wave': ('한 손 흔들기', 'waving, hand up',
             _pose({6: (0.22, 0.12), 7: (0.24, -0.02)})),
    'hand_chest': ('가슴에 손 얹기', 'hand on own chest, gentle expression',
                   _pose({3: (-0.10, 0.32), 4: (0.01, 0.25)})),
    'reach': ('손 내밀기', 'reaching out, hand towards viewer',
              _pose({6: (0.22, 0.25), 7: (0.33, 0.30)})),
    'both_up': ('두 손 들기', 'both arms up, raised hands, excited',
                _pose({3: (-0.17, 0.06), 4: (-0.19, -0.07), 6: (0.17, 0.06), 7: (0.19, -0.07)})),
    'walk': ('걷기', 'walking',
             _pose({3: (-0.10, 0.33), 4: (-0.06, 0.46), 6: (0.16, 0.32), 7: (0.20, 0.45),
                    9: (-0.10, 0.73), 10: (-0.16, 0.95), 12: (0.09, 0.74), 13: (0.13, 0.97)})),
    'sit': ('앉기', 'sitting',
            _pose({8: (-0.06, 0.52), 9: (-0.10, 0.54), 10: (-0.10, 0.78),
                   11: (0.06, 0.52), 12: (0.10, 0.54), 13: (0.10, 0.78),
                   3: (-0.13, 0.34), 4: (-0.10, 0.50), 6: (0.13, 0.34), 7: (0.10, 0.50)})),
    'side': ('옆을 보기', 'looking to the side, three-quarter view',
             _pose({0: (0.04, 0.08), 14: (0.015, 0.06), 15: (0.055, 0.06), 16: None, 17: (0.03, 0.075),
                    2: (-0.08, 0.18), 3: (-0.09, 0.33), 4: (-0.10, 0.47), 5: (0.10, 0.18)})),
}

# 상반신 크게 (같은 자세를 화면 위쪽에 크게 놓음)
CLOSEUP_SCALE = 2.0


def names():
    """[(키, 한국어 이름), ...]"""
    return [(k, v[0]) for k, v in POSES.items()]


def prompt_of(key):
    return POSES[key][1]


def layout(key, width, height, closeup=False, place=0.5):
    """자세 key 를 width x height 화면에 놓은 점 좌표 [(x, y) 또는 None] — 화면 밖 점은 None.
    place: 가로 위치(0 왼쪽 ~ 1 오른쪽). closeup: 상반신을 크게."""
    if key not in POSES:
        raise KeyError(key)
    pts = copy.deepcopy(POSES[key][2])
    if closeup:
        scale = height * 0.92 * CLOSEUP_SCALE
        top = height * 0.06
    else:
        scale = height * 0.84
        top = height * 0.10       # 머리 위로 든 손이 화면 안에 들어오게
    cx = width * min(0.85, max(0.15, place))
    out = []
    for p in pts:
        if p is None:
            out.append(None)
            continue
        x, y = cx + p[0] * scale, top + p[1] * scale
        out.append((x, y) if 0 <= x < width and 0 <= y < height else None)
    return out
