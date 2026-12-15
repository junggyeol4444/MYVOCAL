# PyInstaller 설정: MYVOCAL 엔진을 실행 파일 폴더(onedir)로 묶음
# 사용: pyinstaller --noconfirm myvocal-engine.spec   (studio/engine 폴더에서)
# 러너와 러너가 불러 쓰는 모듈은 다른 python(ACE-Step, onnxruntime 환경)이 읽어야 하므로 .py 그대로 함께 넣음.
# 한국어 형태소 분석기(kiwipiepy)와 모델 파일(kiwipiepy_model)은 엔진 안에서만 씀.
from PyInstaller.utils.hooks import collect_data_files

datas = [
    ('runners/acestep_runner.py', 'runners'),
    ('runners/onnx_runner.py', 'runners'),
    ('runners/rmvpe_runner.py', 'runners'),
    ('runners/image_runner.py', 'runners'),
    ('poses.py', '.'),
    ('score.py', '.'),
    ('korean_g2p.py', '.'),
    ('korean_morph.py', '.'),
    ('tempo.py', '.'),
    ('onnx_voicebank.py', '.'),
    ('curves.py', '.'),
]
datas += collect_data_files('kiwipiepy_model') + collect_data_files('kiwipiepy')

a = Analysis(
    ['main.py'],
    pathex=['.'],
    datas=datas,
    hiddenimports=['labeling', 'melody', 'mv_video', 'poses', 'score_import', 'mastering', 'curves', 'tempo', 'korean_morph', 'pyloudnorm',
                   'kiwipiepy', 'kiwipiepy_model'],
    excludes=['tkinter', 'onnxruntime', 'onnx', 'torch', 'matplotlib', 'IPython', 'pkg_resources', 'setuptools'],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='myvocal-engine', console=True)
coll = COLLECT(exe, a.binaries, a.datas, name='myvocal-engine')
