"""MYVOCAL Studio 설정(settings.json)에 도구 경로를 합쳐 넣고, 앱과 같은 기준으로 준비 상태를 확인합니다.

설정 위치: %APPDATA%\\MYVOCAL Studio\\data\\settings.json (설치본·소스 실행 모두 같음)
사용법: python write_settings.py --engine <studio\\engine 폴더> [--updates 바꿀값.json] [--data-dir 폴더]
"""
import argparse
import json
import os
import sys
from pathlib import Path


def default_data_dir():
    appdata = os.environ.get('APPDATA') or str(Path.home() / 'AppData' / 'Roaming')
    return Path(appdata) / 'MYVOCAL Studio' / 'data'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--engine', required=True)
    ap.add_argument('--updates', default='')
    ap.add_argument('--data-dir', default='')
    ap.add_argument('--report', default='', help='준비 상태를 JSON 으로도 저장할 파일')
    a = ap.parse_args()
    sys.path.insert(0, a.engine)
    import settings as settings_mod

    data_dir = Path(a.data_dir) if a.data_dir else default_data_dir()
    s = settings_mod.Settings(data_dir)
    if a.updates:
        upd = json.loads(Path(a.updates).read_text(encoding='utf-8-sig'))
        # 지금 설정에 바꿀 값만 합침 (save 는 기본값 위에 합치므로 지금 값을 먼저 합쳐서 넘김)
        s.save(settings_mod._merge(s.get(), upd))
        print(f'[MYVOCAL] 설정 저장: {s.path}')
    report = s.check()
    names = {'acestep': 'ACE-Step', 'demucs': 'Demucs', 'applio': 'Applio(RVC)', 'diffsinger': 'DiffSinger',
             'onnx': 'OpenUtau 보이스뱅크(ONNX)', 'mfa': 'MFA 자동 라벨링', 'imagegen': '뮤비 그림(SDXL)', 'ffmpeg': 'ffmpeg'}
    for k, v in report.items():
        mark = '준비됨' if v['ok'] else '확인 필요: ' + ' / '.join(v['problems'])
        print(f'  {names.get(k, k):<24} {mark}')
    if a.report:
        Path(a.report).write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
