"""작업 큐.

GPU 메모리(8~12GB)를 아끼기 위해 무거운 작업은 한 번에 하나만 실행합니다.
각 AI 도구는 별도 프로세스로 실행되므로, 단계가 끝나면 프로세스가 종료되면서 VRAM이 반환됩니다.
"""
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid


def _summary(params):
    """기록용 요청 요약 (긴 값·녹음 데이터는 뺌)."""
    out = {}
    for k, v in (params or {}).items():
        if isinstance(v, (int, float, bool)) or v is None:
            out[k] = v
        elif isinstance(v, str):
            out[k] = v if len(v) <= 300 else v[:300] + '…'
        elif k == 'voice' and isinstance(v, dict):
            out[k] = {'name': v.get('name')}
    return out


class Cancelled(Exception):
    pass


class ToolError(RuntimeError):
    pass


class Job:
    def __init__(self, manager, kind, params, func):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.params = params
        self.func = func
        self.manager = manager
        self.status = 'queued'
        self.progress = 0.0
        self.step = ''
        self.result = None
        self.error = None
        self.created = time.time()
        self._proc = None
        self._cancel = threading.Event()

    def info(self):
        return {'id': self.id, 'kind': self.kind, 'status': self.status,
                'progress': round(self.progress, 4), 'step': self.step,
                'result': self.result, 'error': self.error, 'created': self.created}

    # --- 파이프라인에서 쓰는 함수 ---
    def log(self, text):
        self.manager.emit({'event': 'log', 'job_id': self.id, 'text': text})

    def set_step(self, index, total, label):
        self.step = label
        self.progress = index / max(total, 1)
        self.manager.emit({'event': 'job', 'job': self.info()})
        self.log(f'[{index + 1}/{total}] {label}')

    def check_cancel(self):
        if self._cancel.is_set():
            raise Cancelled()

    def run_tool(self, cmd, cwd=None, env=None):
        """외부 도구 실행. 출력은 한 줄씩 로그로 전달, 실패하면 ToolError."""
        self.check_cancel()
        full_env = os.environ.copy()
        full_env['PYTHONIOENCODING'] = 'utf-8'
        full_env['PYTHONUNBUFFERED'] = '1'
        if env:
            full_env.update(env)
        self.log('$ ' + ' '.join(str(c) for c in cmd))
        kwargs = {}
        if os.name == 'nt':
            kwargs['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP | 0x08000000  # CREATE_NO_WINDOW
        else:
            kwargs['start_new_session'] = True
        try:
            proc = subprocess.Popen([str(c) for c in cmd], cwd=str(cwd) if cwd else None, env=full_env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, **kwargs)
        except OSError as exc:
            raise ToolError(f'실행할 수 없습니다: {cmd[0]} ({exc})') from exc
        self._proc = proc
        tail = []
        try:
            for raw in iter(proc.stdout.readline, b''):
                line = raw.decode('utf-8', errors='replace').rstrip('\r\n')
                # tqdm 진행바는 \r로 갱신되므로 마지막 부분만 보냄
                line = line.split('\r')[-1]
                if line:
                    tail.append(line)
                    del tail[:-30]
                    self.log(line)
            code = proc.wait()
        finally:
            self._proc = None
            proc.stdout.close()
        if self._cancel.is_set():
            raise Cancelled()
        if code != 0:
            raise ToolError(f'도구 실행 실패 (종료 코드 {code})\n' + '\n'.join(tail[-10:]))

    def cancel(self):
        self._cancel.set()
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                                   capture_output=True)
                else:
                    os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                pass


class JobManager:
    HISTORY_MAX = 300

    def __init__(self, emit, history_path=None):
        self.emit = emit
        self.jobs = {}
        self.history_path = history_path
        self.history = self._load_history()
        self._hist_lock = threading.Lock()
        self._queue = queue.Queue()
        self._worker = threading.Thread(target=self._loop, daemon=True)
        self._worker.start()

    def submit(self, kind, params, func):
        job = Job(self, kind, params, func)
        self.jobs[job.id] = job
        self._queue.put(job)
        self.emit({'event': 'job', 'job': job.info()})
        return job.info()

    def cancel(self, job_id):
        job = self.jobs.get(job_id)
        if not job:
            raise KeyError('작업을 찾을 수 없습니다')
        if job.status in ('done', 'failed', 'cancelled'):
            return job.info()
        job.cancel()
        if job.status == 'queued':
            job.status = 'cancelled'
            self.emit({'event': 'job', 'job': job.info()})
            self._record(job)
        return job.info()

    def list(self):
        live = [j.info() for j in self.jobs.values()]
        ids = {j['id'] for j in live}
        old = [h for h in self.history if h['id'] not in ids]
        return sorted(old + live, key=lambda j: j['created'])

    # --- 작업 기록 (앱을 다시 켜도 남도록 파일에 저장) ---
    def _load_history(self):
        if not self.history_path:
            return []
        try:
            with open(self.history_path, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            return []
        out = []
        for h in data if isinstance(data, list) else []:
            if not isinstance(h, dict) or 'id' not in h:
                continue
            if h.get('status') in ('queued', 'running'):
                h['status'], h['step'] = 'cancelled', '앱 종료로 중단됨'
            out.append(h)
        return out[-self.HISTORY_MAX:]

    def _record(self, job):
        if not self.history_path:
            return
        with self._hist_lock:
            info = job.info()
            info['params'] = _summary(job.params)
            self.history = [h for h in self.history if h['id'] != job.id] + [info]
            self.history = self.history[-self.HISTORY_MAX:]
            tmp = str(self.history_path) + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self.history, f, ensure_ascii=False)
            os.replace(tmp, self.history_path)

    def forget(self, job_id):
        with self._hist_lock:
            self.history = [h for h in self.history if h['id'] != job_id]
        self.jobs.pop(job_id, None)

    def wait_idle(self, timeout=None):
        """테스트용: 큐가 빌 때까지 대기."""
        end = None if timeout is None else time.time() + timeout
        while any(j.status in ('queued', 'running') for j in self.jobs.values()):
            if end and time.time() > end:
                return False
            time.sleep(0.05)
        return True

    def _loop(self):
        while True:
            job = self._queue.get()
            if job.status == 'cancelled':
                continue
            job.status = 'running'
            self.emit({'event': 'job', 'job': job.info()})
            try:
                job.result = job.func(job, job.params)
                job.status = 'done'
                job.progress = 1.0
                job.step = '완료'
            except Cancelled:
                job.status = 'cancelled'
                job.step = '취소됨'
            except Exception as exc:  # noqa: BLE001 - 사용자에게 오류 표시
                job.status = 'failed'
                job.error = str(exc) or exc.__class__.__name__
                print(traceback.format_exc(), file=sys.stderr, flush=True)
            self.emit({'event': 'job', 'job': job.info()})
            try:
                self._record(job)
            except OSError as exc:
                print(f'작업 기록 저장 실패: {exc}', file=sys.stderr, flush=True)
