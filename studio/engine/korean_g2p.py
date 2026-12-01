"""한글 음절 -> DiffSinger 음소 변환.

규칙 기반 변환기입니다. 한 음표에 한 음절을 붙이는 가창 입력을 기준으로 합니다.
- 초성: 자음 음소 (ㅇ 초성은 음소 없음)
- 중성: 이중모음을 포함해 모음 하나를 하나의 음소로 취급
- 종성: 대표음 7개(K N T L M P NG)로 정리

음운 변동은 pronounce()가 처리합니다 (이어진 음절끼리만 적용, 쉼표에서 끊김):
ㅎ 탈락·격음화, 연음, 구개음화, 받침 대표음, 비음화, 유음화, 경음화, ㅢ -> ㅣ.
- 띄어쓰기(단어 시작)가 있으면 표준 발음법 제15항처럼 처리 (맛 없다 -> 마덥따)
- 형태소 분석 단서(korean_morph.py)가 있으면 품사·형태소 경계가 필요한 규칙도 적용:
  제24·25항 어간 받침 ㄴ·ㅁ·ㄼ·ㄾ 뒤 어미 된소리, 제27항 관형사형 ㄹ 뒤 된소리,
  제29항 ㄴ 첨가, 제10항 다만(밟-), 제11항 다만(용언 어간 ㄺ + ㄱ)
"""

HANGUL_BASE = 0xAC00
HANGUL_LAST = 0xD7A3

ONSETS = ['g', 'kk', 'n', 'd', 'tt', 'r', 'm', 'b', 'pp', 's', 'ss', '',
          'j', 'jj', 'ch', 'k', 't', 'p', 'h']
NUCLEI = ['a', 'e', 'ya', 'ye', 'eo', 'e', 'yeo', 'ye', 'o', 'wa', 'we', 'we',
          'yo', 'u', 'wo', 'we', 'wi', 'yu', 'eu', 'ui', 'i']
# 종성 인덱스 0은 받침 없음
CODAS = ['', 'K', 'K', 'K', 'N', 'N', 'N', 'T', 'L', 'K', 'M', 'L', 'L', 'L',
         'P', 'L', 'M', 'P', 'P', 'T', 'T', 'NG', 'T', 'T', 'K', 'T', 'P', 'T']

VOWELS = sorted(set(NUCLEI))
CONSONANTS = sorted({p for p in ONSETS if p})
CODA_PHONEMES = sorted({p for p in CODAS if p})
SPECIAL = ['AP', 'SP']


def is_hangul_syllable(ch):
    return len(ch) == 1 and HANGUL_BASE <= ord(ch) <= HANGUL_LAST


def syllable_to_phonemes(ch):
    """한 음절 -> (초성 음소 목록, 모음+종성 음소 목록)."""
    if not is_hangul_syllable(ch):
        raise ValueError(f'한글 음절이 아닙니다: {ch!r}')
    code = ord(ch) - HANGUL_BASE
    onset = code // (21 * 28)
    nucleus = (code % (21 * 28)) // 28
    coda = code % 28
    head = [ONSETS[onset]] if ONSETS[onset] else []
    tail = [NUCLEI[nucleus]]
    if CODAS[coda]:
        tail.append(CODAS[coda])
    return head, tail


def all_phonemes():
    return SPECIAL + CONSONANTS + VOWELS + CODA_PHONEMES


def build_dictionary_text():
    """DiffSinger 사전 파일 내용 (음절\t음소...) — 11,172개 음절 전체."""
    lines = []
    for code in range(HANGUL_BASE, HANGUL_LAST + 1):
        ch = chr(code)
        head, tail = syllable_to_phonemes(ch)
        lines.append(ch + '\t' + ' '.join(head + tail))
    return '\n'.join(lines) + '\n'


def is_vowel(ph):
    return ph in VOWELS


# ---------------- 음운 변동 ----------------
CHO = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ'
JUNG = 'ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ'
JONG = ['', 'ㄱ', 'ㄲ', 'ㄳ', 'ㄴ', 'ㄵ', 'ㄶ', 'ㄷ', 'ㄹ', 'ㄺ', 'ㄻ', 'ㄼ', 'ㄽ', 'ㄾ', 'ㄿ', 'ㅀ',
        'ㅁ', 'ㅂ', 'ㅄ', 'ㅅ', 'ㅆ', 'ㅇ', 'ㅈ', 'ㅊ', 'ㅋ', 'ㅌ', 'ㅍ', 'ㅎ']
# 겹받침 -> (앞, 뒤)
CLUSTER = {'ㄳ': ('ㄱ', 'ㅅ'), 'ㄵ': ('ㄴ', 'ㅈ'), 'ㄶ': ('ㄴ', 'ㅎ'), 'ㄺ': ('ㄹ', 'ㄱ'), 'ㄻ': ('ㄹ', 'ㅁ'),
           'ㄼ': ('ㄹ', 'ㅂ'), 'ㄽ': ('ㄹ', 'ㅅ'), 'ㄾ': ('ㄹ', 'ㅌ'), 'ㄿ': ('ㄹ', 'ㅍ'), 'ㅀ': ('ㄹ', 'ㅎ'),
           'ㅄ': ('ㅂ', 'ㅅ')}
# 받침 대표음 (겹받침은 일반 규칙: ㄺ->ㄱ, ㄼ->ㄹ, ㄻ->ㅁ, ㄿ->ㅂ)
NEUTRAL = {'': '', 'ㄱ': 'ㄱ', 'ㄲ': 'ㄱ', 'ㅋ': 'ㄱ', 'ㄳ': 'ㄱ', 'ㄺ': 'ㄱ',
           'ㄴ': 'ㄴ', 'ㄵ': 'ㄴ', 'ㄶ': 'ㄴ',
           'ㄷ': 'ㄷ', 'ㅅ': 'ㄷ', 'ㅆ': 'ㄷ', 'ㅈ': 'ㄷ', 'ㅊ': 'ㄷ', 'ㅌ': 'ㄷ', 'ㅎ': 'ㄷ',
           'ㄹ': 'ㄹ', 'ㄼ': 'ㄹ', 'ㄽ': 'ㄹ', 'ㄾ': 'ㄹ', 'ㅀ': 'ㄹ',
           'ㅁ': 'ㅁ', 'ㄻ': 'ㅁ', 'ㅂ': 'ㅂ', 'ㅍ': 'ㅂ', 'ㅄ': 'ㅂ', 'ㄿ': 'ㅂ', 'ㅇ': 'ㅇ'}
ASPIRATE = {'ㄱ': 'ㅋ', 'ㄷ': 'ㅌ', 'ㅂ': 'ㅍ', 'ㅈ': 'ㅊ'}
TENSE = {'ㄱ': 'ㄲ', 'ㄷ': 'ㄸ', 'ㅂ': 'ㅃ', 'ㅅ': 'ㅆ', 'ㅈ': 'ㅉ'}
NASAL = {'ㄱ': 'ㅇ', 'ㄷ': 'ㄴ', 'ㅂ': 'ㅁ'}


def _split(ch):
    code = ord(ch) - HANGUL_BASE
    return [CHO[code // 588], JUNG[(code % 588) // 28], JONG[code % 28]]


def _join(cho, jung, jong):
    return chr(HANGUL_BASE + CHO.index(cho) * 588 + JUNG.index(jung) * 28 + JONG.index(jong))


def _combine(first, second):
    """(앞, 뒤) 자음 -> 겹받침 글자 (없으면 None)."""
    for k, v in CLUSTER.items():
        if v == (first, second):
            return k
    return None


N_INSERT_VOWELS = 'ㅣㅑㅕㅛㅠ'


def _pair(a, b, boundary=False, hint=None):
    """앞 음절 a, 뒤 음절 b ([초,중,종] 목록)를 소리 나는 대로 바꿈 (제자리 수정).

    boundary=True: b가 새 단어의 첫 음절 (띄어쓰기). 표준 발음법 15항처럼 모음으로 시작하는 뒷말 앞에서는
    받침을 대표음으로 바꾼 뒤 넘김 (맛 없다 -> 마덥따, 닭 앞에 -> 다가페). 구개음화는 하지 않음.
    hint: 형태소 분석 단서 {'n_insert', 'tense', 'rk', 'balp'} (korean_morph.analyze 참고)
    """
    h = hint or {}
    onset0 = b[0]
    if h.get('n_insert') and a[2] and b[0] == 'ㅇ' and b[1] in N_INSERT_VOWELS:
        b[0] = 'ㄴ'                           # 제29항 ㄴ 첨가: 솜이불 -> 솜니불, 꽃잎 -> 꼰닙, 솔잎 -> 솔립
    if h.get('balp') and a[2] == 'ㄼ' and b[0] != 'ㅇ':
        a[2] = 'ㅂ'                           # 제10항 다만: 밟- 은 자음 앞에서 [밥] (밟고 -> 밥꼬)
    if h.get('rk') and a[2] == 'ㄺ' and b[0] == 'ㄱ':
        a[2], b[0] = 'ㄹ', 'ㄲ'               # 제11항 다만: 용언 어간 ㄺ 은 ㄱ 앞에서 [ㄹ] (맑게 -> 말께)
        return
    _pair_rules(a, b, boundary)
    if h.get('tense') and b[0] == onset0 and b[0] in TENSE:
        b[0] = TENSE[b[0]]                    # 제24·25·27항: 신고 -> 신꼬, 넓게 -> 널께, 할 것 -> 할 껏


def _pair_rules(a, b, boundary=False):
    coda, onset = a[2], b[0]
    if not coda:
        return
    if boundary and onset == 'ㅇ':
        rep = NEUTRAL.get(coda, coda)
        if rep in ('', 'ㅇ'):
            a[2] = rep
            return
        a[2], b[0] = '', rep
        return
    # 1) ㅎ 받침
    if coda in ('ㅎ', 'ㄶ', 'ㅀ'):
        rest = {'ㅎ': '', 'ㄶ': 'ㄴ', 'ㅀ': 'ㄹ'}[coda]
        if onset in ASPIRATE:                 # 좋고 -> 조코, 않다 -> 안타
            a[2], b[0] = rest, ASPIRATE[onset]
            return
        if onset == 'ㅅ':                     # 놓소 -> 노쏘
            a[2], b[0] = rest, 'ㅆ'
            return
        if onset == 'ㅇ':                     # 좋아 -> 조아, 않아 -> 아나
            a[2] = rest
            coda = rest
            if not coda:
                return
        elif onset == 'ㄴ':                   # 놓는 -> 논는, 뚫는 -> 뚤른(아래 유음화)
            a[2] = rest or 'ㄴ'
            coda = a[2]
    # 2) 뒤 초성 ㅎ: 격음화 (먹히다 -> 머키다, 밝히다 -> 발키다, 굳히다 -> 구치다, 꽂히다 -> 꼬치다)
    #    제12항 붙임 2: ㄷ 으로 소리 나는 ㅅ·ㅈ·ㅊ·ㅌ 은 [ㅌ] (옷 한 벌 -> 오탄벌, 낮 한때 -> 나탄때, 꽃향기 -> 꼬턍기)
    if onset == 'ㅎ':
        first, last = CLUSTER.get(coda, ('', coda))
        base = NEUTRAL.get(last, last)
        if last == 'ㅈ' and not boundary:
            base = 'ㅈ'                       # 붙임 1: 받침 ㅈ(ㄵ) + ㅎ -> [ㅊ]
        if base in ASPIRATE:
            a[2] = first
            b[0] = ASPIRATE[base]
            if base == 'ㄷ' and b[1] == 'ㅣ' and not boundary:
                b[0] = 'ㅊ'
            return
    # 3) 연음 (+ 구개음화: 굳이 -> 구지, 같이 -> 가치)
    if b[0] == 'ㅇ' and coda != 'ㅇ':
        if coda in CLUSTER:
            first, last = CLUSTER[coda]
            a[2] = first
            if last == 'ㅅ':
                last = 'ㅆ'                   # 제14항: 겹받침의 ㅅ 은 된소리 (넋이 -> 넉씨, 값을 -> 갑쓸, 없어 -> 업써)
        else:
            a[2], last = '', coda
        if b[1] == 'ㅣ' and last in ('ㄷ', 'ㅌ'):
            last = 'ㅈ' if last == 'ㄷ' else 'ㅊ'
        b[0] = last
        return
    # 4) 받침 대표음
    a[2] = NEUTRAL.get(a[2], a[2])
    coda, onset = a[2], b[0]
    # 5) 비음화·유음화
    if onset == 'ㄹ':
        if coda in ('ㄴ',):
            a[2] = 'ㄹ'                       # 신라 -> 실라
        elif coda in ('ㅁ', 'ㅇ'):
            b[0] = 'ㄴ'                       # 침략 -> 침냑
        elif coda in NASAL:
            b[0] = 'ㄴ'                       # 국립 -> 궁닙
            a[2] = NASAL[coda]
        return
    if coda == 'ㄹ' and onset == 'ㄴ':
        b[0] = 'ㄹ'                           # 칼날 -> 칼랄
        return
    if coda in NASAL and onset in ('ㄴ', 'ㅁ'):
        a[2] = NASAL[coda]                    # 국물 -> 궁물
        return
    # 6) 경음화 (국밥 -> 국빱)
    if coda in ('ㄱ', 'ㄷ', 'ㅂ') and onset in TENSE:
        b[0] = TENSE[onset]


def pronounce(syllables, word_starts=None, fixed=None, hints=None):
    """이어 부르는 음절 목록 -> 소리 나는 대로 바꾼 음절 목록 (한글이 아닌 값은 그대로).

    word_starts[i]: i번째 음절이 새 단어의 시작 (띄어쓰기)
    fixed[i]: 직접 지정한 발음 — 그대로 씀. 앞뒤 음절과의 변동은 직접 지정한 음절이 바뀌지 않을 때만
              다른 쪽에 적용 (각[직접]+도 -> 각또, 국+물[직접] -> 궁물, 닭[직접]+이 -> 닭이)
    hints: 형태소 분석 단서 {'tense': 음절 번호 집합, 'n_insert': 집합, 'rk': 집합, 'balp': 집합}
           tense·n_insert 는 뒤 음절 번호, rk·balp 는 앞 음절(어간 끝) 번호
    """
    n = len(syllables)
    word_starts = word_starts or [False] * n
    fixed = fixed or [None] * n
    hints = hints or {}
    parts = []
    for i, s in enumerate(syllables):
        src = fixed[i] or s
        parts.append(_split(src) if is_hangul_syllable(src) else None)
    for i in range(n - 1):                    # 제10항 다만: 넓죽하다 -> 넙쭈카다, 넓둥글다 -> 넙뚱글다
        if syllables[i] == '넓' and not fixed[i] and syllables[i + 1] in ('죽', '둥') and not word_starts[i + 1]:
            parts[i][2] = 'ㅂ'
    for i in range(n - 1):
        a, b = parts[i], parts[i + 1]
        if a is None or b is None or (fixed[i] and fixed[i + 1]):
            continue
        hint = {k: (i + 1 in hints.get(k, ())) for k in ('tense', 'n_insert')}
        hint.update({k: (i in hints.get(k, ())) for k in ('rk', 'balp')})
        if not fixed[i] and not fixed[i + 1]:
            _pair(a, b, boundary=bool(word_starts[i + 1]), hint=hint)
            continue
        ca, cb = list(a), list(b)
        _pair(ca, cb, boundary=bool(word_starts[i + 1]), hint=hint)
        if (fixed[i] and ca != a) or (fixed[i + 1] and cb != b):
            continue                          # 직접 지정한 발음이 바뀌는 변동은 적용하지 않음
        a[:], b[:] = ca, cb
    out = []
    for i, (s, p) in enumerate(zip(syllables, parts)):
        if fixed[i]:
            out.append(fixed[i])
            continue
        if p is None:
            out.append(s)
            continue
        if p[0] != 'ㅇ' and p[1] == 'ㅢ':
            p[1] = 'ㅣ'                       # 희망 -> 히망
        p[2] = NEUTRAL.get(p[2], p[2])        # 마지막 받침 대표음
        out.append(_join(*p))
    return out


def onset_of(ch):
    return _split(ch)[0] if is_hangul_syllable(ch) else ''


def nucleus_of(ch):
    return _split(ch)[1] if is_hangul_syllable(ch) else ''


def coda_of(ch):
    return _split(ch)[2] if is_hangul_syllable(ch) else ''
