# PyInstaller 설정: MYVOCAL 엔진을 실행 파일 폴더(onedir)로 묶음
# 사용: pyinstaller --noconfirm myvocal-engine.spec   (studio/engine 폴더에서)
# 러너와 러너가 불러 쓰는 모듈은 다른 python(ACE-Step, onnxruntime 환경)이 읽어야 하므로 .py 그대로 함께 넣음.
datas = [
    ('runners/acestep_runner.py', 'runners'),
    ('runners/onnx_runner.py', 'runners'),
    ('score.py', '.'),
    ('korean_g2p.py', '.'),
    ('onnx_voicebank.py', '.'),
    ('curves.py', '.'),
]

a = Analysis(
    ['main.py'],
    pathex=['.'],
    datas=datas,
    hiddenimports=['labeling', 'score_import', 'mastering', 'curves', 'pyloudnorm'],
    excludes=['tkinter', 'onnxruntime', 'onnx', 'torch', 'matplotlib', 'IPython', 'pkg_resources', 'setuptools'],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='myvocal-engine', console=True)
coll = COLLECT(exe, a.binaries, a.datas, name='myvocal-engine')
