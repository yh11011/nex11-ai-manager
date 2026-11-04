"""Desktop HTTP routes. SQL and state transitions stay in db.py."""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
import weakref
from pathlib import Path
from threading import Lock

from anyio import CancelScope
from fastapi import Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import db

MAX_ARTIFACT = 512 * 1024 * 1024
_upload_locks = weakref.WeakValueDictionary()
_upload_locks_guard = Lock()


class Registration(BaseModel):
    installation_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    label: str = Field(pattern=r'^[A-Za-z0-9_-]{1,45}$')


class Inventory(BaseModel):
    markdown: str = Field(max_length=100000)


class DesktopWork(BaseModel):
    request_key: str = Field(min_length=1, max_length=100)
    machine: str = Field(min_length=1, max_length=80)
    repository: str = Field(pattern=r'^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?$')
    commit_sha: str = Field(pattern=r'^[0-9a-f]{40}$')
    instruction: str = Field(min_length=1, max_length=60000)
    reason: str = Field(min_length=1, max_length=2000)
    artifacts: list[str] = Field(default_factory=list, max_length=30)

    def validate_paths(self):
        for pattern in self.artifacts:
            if not pattern or len(pattern) > 500 or '\\' in pattern or pattern.startswith('/') or ':' in pattern or '..' in pattern.split('/'):
                raise ValueError('Artifact patterns must be relative to the isolated project')


class Attempt(BaseModel):
    run_id: str = Field(pattern=r'^[0-9a-f]{32}$')
    message: str = Field(default='', max_length=40000)


class Result(Attempt):
    status: str = Field(pattern=r'^(completed|failed)$')
    output: str = Field(default='', max_length=60000)
    error: str | None = Field(default=None, max_length=5000)
    result_commit: str | None = Field(default=None, pattern=r'^[0-9a-f]{40}$')


def detail(job):
    result = dict(job)
    result['artifacts'] = db.desktop_artifacts_for_job(job['id'])
    machine = db.desktop_presence(job['machine'])
    result['waiting_reason'] = ('等待電腦上線' if result['status'] == 'queued' and
                                (not machine or machine['disabled'] or (machine['last_seen'] or 0) < db.now() - 60) else
                                '等待核對本機執行紀錄' if result['status'] == 'needs_recovery' else '')
    return result


def prepare_artifact_upload(job_id, machine, run_id, offset, total):
    with db.connect() as conn:
        db.desktop_attempt(conn, job_id, machine, run_id)
    root = db.DATA_DIR / 'desktop-artifacts'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if offset is not None and (offset < 0 or total is None or total < 0 or total > MAX_ARTIFACT or offset > total):
        raise HTTPException(400, 'Invalid upload offset or total')
    fd, temporary = tempfile.mkstemp(dir=root)
    return os.fdopen(fd, 'wb'), Path(temporary)


def write_artifact_upload(stream, checksum, chunk):
    checksum.update(chunk)
    stream.write(chunk)


def close_artifact_upload(stream, temporary):
    try:
        stream.close()
    finally:
        temporary.unlink(missing_ok=True)


def finish_artifact_upload(job_id, machine, run_id, filename, sha256, temporary, checksum, size, offset, total):
    key = (job_id, run_id, filename, sha256)
    with _upload_locks_guard:
        lock = _upload_locks.get(key)
        if lock is None:
            lock = Lock()
            _upload_locks[key] = lock
    # Keep assembly, checksum and publication together now that requests can
    # finalize concurrently. Independent artifacts use independent locks.
    with lock:
        return finalize_artifact_upload(job_id, machine, run_id, filename, sha256,
                                        temporary, checksum, size, offset, total)


def finalize_artifact_upload(job_id, machine, run_id, filename, sha256, temporary, checksum, size, offset, total):
    root = temporary.parent
    if offset is not None:
        # The DB transaction serializes chunk writes and validates duplicate bytes.
        key = hashlib.sha256(f'{job_id}:{run_id}:{filename}:{sha256}'.encode()).hexdigest()
        partial = root / (key + '.partial')
        received = db.write_desktop_chunk(job_id, machine, run_id, partial, temporary.read_bytes(), offset, total)
        if received < total:
            return {'received': received, 'complete': False}
        digest = hashlib.sha256()
        with partial.open('rb') as content:
            for block in iter(lambda: content.read(1024 * 1024), b''):
                digest.update(block)
        if digest.hexdigest() != sha256:
            partial.unlink(missing_ok=True)
            raise HTTPException(400, 'Artifact checksum mismatch')
        size = received
        os.replace(partial, temporary)
    elif checksum.hexdigest() != sha256:
        raise HTTPException(400, 'Artifact checksum mismatch')
    # Recheck acceptance after streaming; the task may have been canceled.
    os.replace(temporary, root / sha256)
    return db.record_desktop_artifact(job_id, machine, run_id, filename, size, sha256)


def register_routes(app, owner, machine_auth):
    @app.get('/ai/api/desktop/installer')
    def installer(_=Depends(owner)):
        root = db.DATA_DIR / 'desktop-release'
        metadata = root / 'release.json'
        if not metadata.is_file():
            raise HTTPException(503, 'Windows installer is still being built')
        import json
        release = json.loads(metadata.read_text())
        path = root / 'AI-Manager-Setup.exe'
        if not path.is_file():
            raise HTTPException(503, 'Windows installer unavailable')
        return FileResponse(path, filename='AI-Manager-Setup.exe', media_type='application/octet-stream',
                            headers={'Cache-Control': 'private, no-store', 'X-Installer-Commit': release['commit'], 'X-Checksum-SHA256': release['sha256']})

    @app.get('/ai/api/mobile/release')
    def mobile_release(_=Depends(owner)):
        root = db.DATA_DIR / 'mobile-release'
        metadata = root / 'release.json'
        path = root / 'AI-Manager.apk'
        if not metadata.is_file() or not path.is_file():
            return {'available': False}
        import json
        release = json.loads(metadata.read_text())
        return {'available': True, **release}

    @app.get('/ai/api/mobile/apk')
    def mobile_apk(_=Depends(owner)):
        root = db.DATA_DIR / 'mobile-release'
        metadata = root / 'release.json'
        if not metadata.is_file():
            raise HTTPException(503, 'Android APK is still being built')
        import json
        release = json.loads(metadata.read_text())
        path = root / 'AI-Manager.apk'
        if not path.is_file():
            raise HTTPException(503, 'Android APK unavailable')
        return FileResponse(path, filename='AI-Manager.apk', media_type='application/vnd.android.package-archive',
                            headers={'Cache-Control': 'private, no-store', 'X-App-Commit': release['commit'],
                                     'X-Checksum-SHA256': release['sha256']})

    @app.post('/ai/api/desktop/register')
    def register(body: Registration, _=Depends(owner)):
        try:
            return db.register_desktop(body.installation_id, body.label)
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    @app.post('/ai/api/desktop/machines/{name}/enable')
    def enable(name: str, _=Depends(owner)):
        try:
            db.enable_desktop(name)
        except ValueError as exc:
            raise HTTPException(404, str(exc))
        return {'ok': True}

    @app.get('/ai/api/tools')
    def tools(_=Depends(owner)):
        return db.tool_inventories()

    @app.post('/ai/api/desktop/tools')
    def sync_tools(body: Inventory, machine=Depends(machine_auth)):
        db.save_tool_inventory(machine, body.markdown)
        return {'ok': True}

    @app.post('/ai/api/tasks/{task_id}/desktop-jobs')
    def create(task_id: str, body: DesktopWork, _=Depends(owner)):
        try:
            body.validate_paths()
            return detail(db.create_desktop_job(task_id, **body.model_dump()))
        except ValueError as exc:
            raise HTTPException(409, str(exc))

    @app.get('/ai/api/tasks/{task_id}/desktop-jobs')
    def jobs(task_id: str, _=Depends(owner)):
        return [detail(j) for j in db.desktop_jobs_for_task(task_id)]

    @app.post('/ai/api/desktop/claim')
    def claim(machine=Depends(machine_auth)):
        return db.claim_desktop_job(machine)

    @app.get('/ai/api/desktop/jobs')
    def active(machine=Depends(machine_auth)):
        return db.desktop_active_jobs(machine)

    @app.get('/ai/api/desktop/jobs/{job_id}')
    def get_job(job_id: str, machine=Depends(machine_auth)):
        job = db.desktop_job(job_id, machine)
        if not job:
            raise HTTPException(404, 'Work not found')
        return detail(job)

    @app.post('/ai/api/desktop/jobs/{job_id}/heartbeat')
    def heartbeat(job_id: str, body: Attempt, machine=Depends(machine_auth)):
        try:
            db.heartbeat_desktop(job_id, machine, body.run_id, body.message)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        return {'ok': True}

    @app.post('/ai/api/desktop/jobs/{job_id}/finish')
    def finish(job_id: str, body: Result, machine=Depends(machine_auth)):
        try:
            db.finish_desktop(job_id, machine, body.run_id, body.status, body.output, body.error, body.result_commit)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        return {'ok': True}

    @app.put('/ai/api/desktop/jobs/{job_id}/artifacts/{filename}')
    async def upload(job_id: str, filename: str, request: Request, run_id: str, sha256: str, offset: int | None = None, total: int | None = None, machine=Depends(machine_auth)):
        if not re.fullmatch(r'[0-9a-f]{64}', sha256) or not re.fullmatch(r'[0-9a-f]{32}', run_id) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,179}', filename):
            raise HTTPException(400, 'Invalid artifact metadata')
        try:
            stream, temporary = await run_in_threadpool(prepare_artifact_upload, job_id, machine, run_id, offset, total)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        chunked = offset is not None
        size, checksum = 0, hashlib.sha256()
        try:
            async for chunk in request.stream():
                size += len(chunk)
                if size > (8 * 1024 * 1024 if chunked else MAX_ARTIFACT):
                    raise HTTPException(413, 'Artifact exceeds 512 MiB')
                await run_in_threadpool(write_artifact_upload, stream, checksum, chunk)
            await run_in_threadpool(stream.close)
            try:
                return await run_in_threadpool(finish_artifact_upload, job_id, machine, run_id, filename,
                                               sha256, temporary, checksum, size, offset, total)
            except ValueError as exc:
                raise HTTPException(409, str(exc))
        finally:
            # A disconnected request still owns its file until the worker closes it.
            with CancelScope(shield=True):
                await run_in_threadpool(close_artifact_upload, stream, temporary)

    @app.get('/ai/api/desktop/artifacts/{artifact_id}')
    def download(artifact_id: str, _=Depends(owner)):
        artifact = db.desktop_artifact(artifact_id)
        if not artifact:
            raise HTTPException(404, 'Artifact not found')
        path = db.DATA_DIR / 'desktop-artifacts' / artifact['sha256']
        if not path.is_file():
            raise HTTPException(404, 'Artifact file missing')
        return FileResponse(path, filename=artifact['filename'], media_type='application/octet-stream',
                            headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})
