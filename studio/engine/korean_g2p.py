"""한글 음절 -> DiffSinger 음소 변환.

규칙 기반의 단순 변환기입니다. 한 음표에 한 음절을 붙이는 가창 입력을 기준으로 합니다.
- 초성: 자음 음소 (ㅇ 초성은 음소 없음)
- 중성: 이중모음을 포함해 모음 하나를 하나의 음소로 취급
- 종성: 대표음 7개(K N T L M P NG)로 정리

한계: 연음, 경음화, 비음화 같은 음운 변동은 처리하지 않습니다.
가사를 소리 나는 대로 적으면(예: "먹어" -> "머거") 그대로 반영됩니다.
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
