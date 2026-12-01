"""형태소 분석(Kiwi, kiwipiepy)으로 품사·형태소 경계가 필요한 표준 발음 규칙의 단서를 만듦.

kiwipiepy 가 없으면 available() 이 False 이고 analyze() 는 None 을 돌려줌 (일반 규칙만 적용).
적용하는 규칙 (표준 발음법):
- 제24항: 어간 받침 ㄴ(ㄵ)·ㅁ(ㄻ) 뒤 어미 첫소리 ㄱ·ㄷ·ㅅ·ㅈ 된소리 (신고 -> 신꼬, 앉고 -> 안꼬, 삼고 -> 삼꼬)
          피동·사동 접미사 '-기-' 는 어간에 붙어 분석되므로 제외됨 (안기다, 감기다)
- 제25항: 어간 받침 ㄼ·ㄾ 뒤 어미 첫소리 ㄱ·ㄷ·ㅅ·ㅈ 된소리 (넓게 -> 널께, 핥다 -> 할따)
- 제27항: 관형사형 -(으)ㄹ 뒤 ㄱ·ㄷ·ㅂ·ㅅ·ㅈ 된소리 (할 것을 -> 할꺼슬, 갈 곳 -> 갈꼳), -(으)ㄹ로 시작하는 어미
          (할수록 -> 할쑤록, 갈게요 -> 갈께요)
- 제29항 ㄴ 첨가: 앞말이 자음으로 끝나고 뒷말 첫음절이 이·야·여·요·유일 때
  · 한 단어 안: 형태소 분석기가 두 형태소로 나눈 경우만 (콩엿, 밤윷, 직행열차, 영업용, 맨입, 한여름 ...)
    분석기가 한 단어로 보는 합성어(솜이불, 꽃잎, 담요 ...)는 적용되지 않음 -> 필요하면 발음 직접 지정
  · 띄어 쓴 두 단어 (제29항 붙임 2, 이어서 한 마디로 부를 때) — 표준 발음법 예시에 있는 짜임만:
    관형사형+명사(할 일, 먹은 엿), 명사+용언(옷 입다), 부사+용언(잘 입다), 수사+명사(삼 연대)
    (붙여 쓴 수사+수사 '스물여섯' 은 한 단어 안 규칙으로 적용)
  · 다만 조항의 예외(송별연, 등용문)는 넣지 않음
- 제10항 다만: 밟- 은 자음 앞에서 [밥] (밟고 -> 밥꼬)
- 제11항 다만: 용언 어간 받침 ㄺ 은 ㄱ 앞에서 [ㄹ] (맑게 -> 말께, 읽고 -> 일꼬)
적용하지 않는 규칙: 제26항(한자어 ㄹ 뒤 된소리), 제28항(사이시옷 없는 합성어 된소리) — 낱말마다 달라서 사전 정보가 필요
"""
import threading

import korean_g2p as g2p

STEM_TAGS = {'VV', 'VA', 'VX'}
CONTENT_LEFT = {'NNG', 'NNP', 'NNB', 'NR'}
CONTENT_RIGHT = {'NNG', 'NNP', 'NNB', 'NR', 'VV', 'VA'}
# 제29항 예시에 나온 접두사 (불일치·몰인정처럼 한자어 접두사는 ㄴ 첨가가 없는 경우가 많아 예시에 있는 것만)
N_PREFIXES = {'맨', '한', '홑', '신'}
N_SUFFIXES = {'용', '율'}                      # 제29항 예시: 영업-용, 백분-율
N_EXCEPTIONS = {'송별연', '등용문'}             # 제29항 다만
STEM_TENSE_CODAS = {'ㄴ', 'ㄵ', 'ㅁ', 'ㄻ', 'ㄼ', 'ㄾ'}
ENDING_TENSE_ONSETS = {'ㄱ', 'ㄷ', 'ㅅ', 'ㅈ'}
ETM_TENSE_ONSETS = {'ㄱ', 'ㄷ', 'ㅂ', 'ㅅ', 'ㅈ'}
RIEUL_FORMS = ('ᆯ', '을', 'ㄹ')

_lock = threading.Lock()
_kiwi = None
_error = None


def _load():
    global _kiwi, _error
    with _lock:
        if _kiwi is None and _error is None:
            try:
                from kiwipiepy import Kiwi
                # 오타 교정·다어절 사전은 쓰지 않음 (리눅스에서 잰 프로세스 메모리 약 515MB -> 약 330MB, 시험한 예시 65개의 분석 결과는 같았음)
                _kiwi = Kiwi(load_typo_dict=False, load_multi_dict=False)
            except Exception as exc:      # 선택 기능: 설치 안 됨·모델 오류 모두 "사용 불가"로 처리
                _error = f'{type(exc).__name__}: {exc}'
    return _kiwi


def status():
    _load()
    version = None
    if _kiwi is not None:
        try:
            import kiwipiepy
            version = kiwipiepy.__version__
        except (ImportError, AttributeError):
            pass
    return {'available': _kiwi is not None, 'error': _error, 'version': version}


def available():
    return _load() is not None


def _tag(t):
    return t[1].split('-')[0]


def hints_from_tokens(tokens, syllables, char_to_syl):
    """tokens: [(form, tag, start, len)] (Kiwi 결과, 글자 위치는 띄어쓰기 포함 문자열 기준)
    char_to_syl: 문자열 위치 -> 음절 번호. 반환: pronounce() 의 hints."""
    hints = {'tense': set(), 'n_insert': set(), 'rk': set(), 'balp': set()}
    toks = [t for t in tokens if t[3] > 0]

    def syl(pos):
        return char_to_syl.get(pos)

    for k, t in enumerate(toks):
        form, tag, start, length = t[0], _tag(t), t[2], t[3]
        end = start + length
        nxt = next((u for u in toks[k + 1:] if u[2] >= end), None)
        # 제24·25항, 제11항 다만, 제10항 다만: 어간 + 어미
        if tag in STEM_TAGS:
            i = syl(end - 1)
            if form == '밟' and i is not None:
                hints['balp'].add(i)
            ending = next((u for u in toks[k + 1:] if u[2] == end), None)
            if ending is not None and _tag(ending).startswith('E') and i is not None:
                j = syl(end)
                if j == i + 1:
                    coda, onset = g2p.coda_of(syllables[i]), g2p.onset_of(syllables[j])
                    if coda in STEM_TENSE_CODAS and onset in ENDING_TENSE_ONSETS:
                        hints['tense'].add(j)
                    if coda == 'ㄺ' and onset == 'ㄱ':
                        hints['rk'].add(i)
        # 제27항: 관형사형 ㄹ 뒤, -(으)ㄹ로 시작하는 어미
        if tag.startswith('E') and form.startswith(RIEUL_FORMS):
            i = syl(start)
            if i is not None and g2p.coda_of(syllables[i]) == 'ㄹ':
                if length >= 2:
                    j = syl(start + 1)
                    if j == i + 1 and g2p.onset_of(syllables[j]) in ETM_TENSE_ONSETS:
                        hints['tense'].add(j)
                elif tag == 'ETM' and nxt is not None:
                    j = syl(nxt[2])
                    if j == i + 1 and g2p.onset_of(syllables[j]) in ETM_TENSE_ONSETS:
                        hints['tense'].add(j)
        # 제29항 ㄴ 첨가
        if nxt is None:
            continue
        i, j = syl(end - 1), syl(nxt[2])
        if i is None or j != i + 1:
            continue
        right = syllables[j]
        if not g2p.coda_of(syllables[i]) or g2p.onset_of(right) != 'ㅇ' or g2p.nucleus_of(right) not in g2p.N_INSERT_VOWELS:
            continue
        rtag = _tag(nxt)
        spaced = nxt[2] > end
        if spaced:
            ok = (tag == 'ETM' and rtag in CONTENT_LEFT) or (tag in CONTENT_LEFT and rtag in ('VV', 'VA')) \
                or (tag == 'MAG' and rtag in ('VV', 'VA')) or (tag == 'NR' and rtag in CONTENT_LEFT)
        else:
            left_ok = tag in CONTENT_LEFT or tag == 'MAG' or (tag == 'XPN' and form in N_PREFIXES)
            right_ok = rtag in CONTENT_RIGHT or (rtag == 'XSN' and nxt[0] in N_SUFFIXES)
            ok = left_ok and right_ok
        if ok:
            first = syl(start)
            last = syl(nxt[2] + nxt[3] - 1)
            surface = ''.join(syllables[(i if first is None else first):(j if last is None else last) + 1])
            if not any(e in surface for e in N_EXCEPTIONS):
                hints['n_insert'].add(j)
    return hints


def analyze(syllables, word_starts=None):
    """음절 목록(+단어 시작 표시) -> pronounce() 의 hints. 분석기가 없으면 None."""
    kiwi = _load()
    if kiwi is None or not syllables or not all(g2p.is_hangul_syllable(s) for s in syllables):
        return None
    text, char_to_syl = [], {}
    for i, s in enumerate(syllables):
        if i and word_starts and word_starts[i]:
            text.append(' ')
        char_to_syl[len(text)] = i
        text.append(s)
    try:
        with _lock:
            toks = kiwi.tokenize(''.join(text))
    except Exception:                     # 분석 실패 시 일반 규칙만 적용
        return None
    return hints_from_tokens([(t.form, t.tag, t.start, t.len) for t in toks], syllables, char_to_syl)
