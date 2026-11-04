"""Packaged Windows worker. Credential bootstrap is stdin only, never argv/disk."""
from __future__ import annotations

import glob
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import tool_inventory
from runner import cli_command, TaskProgress, PROGRESS_INSTRUCTION, clean_output


class Worker:
    def __init__(self, bootstrap):
        self.root = Path(bootstrap['root']).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.url = bootstrap['url'].rstrip('/')
        self.token = bootstrap['machine_token']
        self.machine = bootstrap['machine_name']
        self.client = httpx.Client(base_url=self.url, headers={'Authorization': 'Bearer ' + self.token}, timeout=30)
        self.last_tools = 0

    def api(self, method, path, body=None):
        response = self.client.request(method, '/ai/api/desktop' + path, json=body)
        response.raise_for_status()
        return response.json()

    def state(self, **fields):
        print(json.dumps(fields, ensure_ascii=False), flush=True)

    def journal_path(self, job):
        return self.root / 'jobs' / job['id'] / 'journal.json'

    def journal(self, job, values):
        path = self.journal_path(job)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'run_id': job['run_id'], **values}, ensure_ascii=False), encoding='utf-8')
        temporary.replace(path)

    def heartbeat(self, job, message=''):
        return self.api('POST', f"/jobs/{job['id']}/heartbeat", {'run_id': job['run_id'], 'message': message})

    def command(self, job, args, cwd, input_text=None):
        self.heartbeat(job)
        flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
        proc = subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', **flags)
        if input_text is not None:
            proc.stdin.write(input_text)
            proc.stdin.close()
        records = queue.Queue()
        def read():
            for line in proc.stdout:
                records.put(line)
            records.put(None)
        threading.Thread(target=read, daemon=True).start()
        output, finished, last = [], False, 0
        reporter = TaskProgress(lambda message: self.heartbeat(job, message))
        offline_since = None
        try:
            while not finished or proc.poll() is None:
                try:
                    line = records.get(timeout=1)
                    if line is None:
                        finished = True
                    else:
                        output.append(line)
                        if sum(len(x) for x in output) > 200000:
                            output = output[-300:]
                        try:
                            item = json.loads(line)
                            reporter.consume(item, 'codex')
                        except (ValueError, TypeError, KeyError):
                            pass
                except queue.Empty:
                    pass
                if time.time() - last > 15:
                    try:
                        self.heartbeat(job)
                        offline_since = None
                    except httpx.HTTPStatusError:
                        self.stop(proc)
                        raise
                    except httpx.TransportError:
                        offline_since = offline_since or time.time()
                        if time.time() - offline_since > 75:
                            self.stop(proc)
                            raise RuntimeError('連線中斷；已停止本機程序，需檢查執行紀錄')
                    last = time.time()
            code = proc.wait()
            text = ''.join(output)
            if code:
                # Git errors can contain remote/auth details. Keep them local.
                (self.journal_path(job).parent / 'diagnostic.log').write_text(text, encoding='utf-8')
                raise RuntimeError(f'{Path(args[0]).name} exited with code {code}; 詳細紀錄保留在本機')
            return text
        finally:
            if proc.poll() is None:
                self.stop(proc)
            proc.stdout.close()

    @staticmethod
    def stop(proc):
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True)
        else:
            proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def perform(self, job):
        work = self.journal_path(job).parent / 'source'
        self.journal(job, {'phase': 'started'})
        if not re.fullmatch(r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?', job['repository']) or not re.fullmatch(r'[0-9a-f]{40}', job['commit_sha']):
            raise RuntimeError('Invalid GitHub version')
        self.command(job, ['git', 'clone', '--no-checkout', '--', job['repository'], str(work)], self.root)
        self.command(job, ['git', 'fetch', 'origin', job['commit_sha']], work)
        self.command(job, ['git', 'checkout', '--detach', job['commit_sha']], work)
        actual = self.command(job, ['git', 'rev-parse', 'HEAD'], work).strip()
        if actual != job['commit_sha']:
            raise RuntimeError('GitHub commit verification failed')
        self.command(job, ['git', 'switch', '-c', 'ai-desktop/' + job['id']], work)
        prompt = (f"本機子工作 {job['id']}；原任務 {job['task_id']}。只完成以下步驟，不宣告原任務完成。\n"
                  f"VPS 派送原因：{job['reason']}\n{job['instruction']}\n"
                  f"工具文件：{self.root / 'TOOLS.md'}\n專案版本：{actual}\n"
                  f"預期產物：{job['artifacts_json']}\n"
                  '依專案 AGENTS.md 操作與驗證。若修改原始碼需要交回 VPS，推送目前獨立分支並回報 commit。'
                  '不要把憑證、密碼或私人設定寫入輸出；不要操作其他任務目錄。' + PROGRESS_INSTRUCTION)
        raw = self.command(job, cli_command('codex', str(work), None), work, prompt)
        messages = []
        failed = False
        for line in raw.splitlines():
            try:
                item = json.loads(line)
                if item.get('type') == 'turn.failed':
                    failed = True
                if item.get('type') == 'item.completed' and item.get('item', {}).get('type') == 'agent_message':
                    messages.append(item['item'].get('text', ''))
            except (ValueError, TypeError):
                continue
        if failed:
            raise RuntimeError('Codex reported a failed turn')
        result_commit = self.command(job, ['git', 'rev-parse', 'HEAD'], work).strip()
        if result_commit != actual:
            # Only advertise changes if the desktop's commit was actually pushed.
            refs = self.command(job, ['git', 'ls-remote', 'origin', 'refs/heads/ai-desktop/' + job['id']], work)
            if not refs.startswith(result_commit + '\t'):
                raise RuntimeError('修改尚未推送到 GitHub；請核對本機分支後恢復')
        files = []
        patterns = json.loads(job['artifacts_json'])
        for pattern in patterns:
            if '..' in pattern.split('/') or pattern.startswith('/') or '\\' in pattern or ':' in pattern:
                raise RuntimeError('Unsafe artifact pattern')
            matches = [Path(p) for p in glob.glob(str(work / pattern), recursive=True) if Path(p).is_file()]
            if not matches:
                raise RuntimeError('預期產物不存在：' + pattern)
            for path in matches:
                resolved = path.resolve()
                if not resolved.is_relative_to(work.resolve()) or path.is_symlink():
                    raise RuntimeError('Artifact escapes the working directory')
                if resolved not in files:
                    files.append(resolved)
        output = clean_output('\n'.join(messages))[-60000:]
        report = self.journal_path(job).parent / 'step-report.txt'
        report.write_text(f"Task: {job['task_id']}\nStep: {job['id']}\nSource commit: {actual}\nResult commit: {result_commit}\n\n{output}\n", encoding='utf-8')
        files.append(report)
        result = {'status': 'completed', 'output': output, 'result_commit': result_commit if result_commit != actual else None}
        # Persist before network operations. On retry only upload/finish; never run AI again.
        self.journal(job, {'phase': 'upload_pending', 'result': result, 'files': [str(p) for p in files]})
        self.deliver(job, result, files)

    def deliver(self, job, result, files):
        self.heartbeat(job)
        names = set()
        for path in files:
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
            checksum = digest.hexdigest()
            filename = re.sub(r'[^A-Za-z0-9._-]', '_', path.name)
            if not filename or not filename[0].isalnum():
                filename = 'artifact-' + filename
            filename = filename[:130]
            if filename in names:
                filename = checksum[:12] + '-' + filename
            names.add(filename)
            if path.stat().st_size > 512 * 1024 * 1024:
                raise RuntimeError('Artifact exceeds 512 MiB')
            size = path.stat().st_size
            with path.open('rb') as stream:
                offset = 0
                while True:
                    chunk = stream.read(8 * 1024 * 1024)
                    response = self.client.put(f'/ai/api/desktop/jobs/{job["id"]}/artifacts/{filename}',
                        params={'run_id': job['run_id'], 'sha256': checksum, 'offset': offset, 'total': size},
                        content=chunk, timeout=120)
                    response.raise_for_status()
                    offset += len(chunk)
                    self.heartbeat(job)
                    if offset == size:
                        break
            self.heartbeat(job)
        self.api('POST', f"/jobs/{job['id']}/finish", {'run_id': job['run_id'], **result})
        self.journal(job, {'phase': 'done', 'result': result})

    def recover(self, job):
        path = self.journal_path(job)
        try:
            saved = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            saved = {}
        if saved.get('run_id') == job['run_id'] and saved.get('phase') == 'upload_pending':
            self.deliver(job, saved['result'], [Path(p) for p in saved['files']])
        else:
            result = saved.get('result') if saved.get('run_id') == job['run_id'] else None
            self.api('POST', f"/jobs/{job['id']}/finish", {'run_id': job['run_id'], **(result or {
                'status': 'failed', 'output': '', 'error': '本機執行曾中斷；已保留工作目錄，請檢查副作用後再建立下一個步驟'})})
            self.journal(job, {'phase': 'done'})

    def legacy(self):
        import agent
        import client
        # Bootstrap remains memory-only. Existing companion methods are reused.
        cfg = {'url': self.url, 'machine_name': self.machine, 'machine_token': self.token}
        agent.config = lambda: cfg
        task = agent.api('POST', '/ai/api/agent/claim', {})
        if not task:
            return
        self.state(status='執行本機任務', task=task['id'])
        try:
            agent.perform(task)
        except Exception:
            agent.api('POST', f"/ai/api/agent/tasks/{task['id']}/finish", {'status': 'paused', 'error': '本機任務失敗；請檢查工具與本機紀錄'})

    def run(self):
        while True:
            try:
                refresh = self.root / 'refresh-tools'
                if time.time() - self.last_tools > 900 or refresh.exists():
                    self.api('POST', '/tools', {'markdown': tool_inventory.generate(self.root)})
                    import model_capabilities
                    models = {}
                    for provider in ('codex', 'agy'):
                        try:
                            models[provider] = model_capabilities.probe_models(provider)
                        except Exception:
                            models[provider] = []
                    self.api('POST', '/model-capabilities', models)
                    self.last_tools = time.time()
                    refresh.unlink(missing_ok=True)
                active = self.api('GET', '/jobs')
                if active:
                    for job in active:
                        self.recover(job)
                else:
                    job = self.api('POST', '/claim', {})
                    if job:
                        self.state(status='執行本機步驟', job=job['id'])
                        try:
                            self.perform(job)
                        except httpx.TransportError:
                            raise  # Journal recovery handles connection failures.
                        except Exception as exc:
                            saved = json.loads(self.journal_path(job).read_text(encoding='utf-8'))
                            if saved.get('phase') == 'upload_pending':
                                raise  # Keep built files for upload retry.
                            result = {'status': 'failed', 'output': '', 'error': str(exc)[:5000] if not isinstance(exc, httpx.HTTPStatusError) else '工作已取消或機器授權失效'}
                            self.journal(job, {'phase': 'upload_pending', 'result': result, 'files': []})
                            self.deliver(job, result, [])
                    else:
                        self.legacy()
                self.state(status='已連線', machine=self.machine)
            except Exception:
                self.state(status='等待連線或復原', machine=self.machine)
            time.sleep(5)


if __name__ == '__main__':
    if '--self-test' in sys.argv:
        import agent, client, cli_paths
        print('Packaged worker imports OK')
        sys.exit(0)
    bootstrap = json.loads(sys.stdin.readline())
    import db
    db.DATA_DIR = Path(bootstrap['root']) / 'private'
    db.DB_PATH = db.DATA_DIR / 'tasks.sqlite3'
    Worker(bootstrap).run()
