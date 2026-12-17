"""MCP 2.0 event RPCs share FastMCP's verified tool registry and OAuth context."""
from __future__ import annotations

import json
import logging

from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser
from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

import mcp_events
from oauth import DatabaseTokenVerifier, SCOPES, rate

VERSION = '2026-07-28'
WWW_AUTH_CHALLENGE = f'Bearer resource_metadata="https://nex11.me/.well-known/oauth-protected-resource/ai/mcp", scope="{SCOPES}"'
logger = logging.getLogger("uvicorn.error")


class EventMcpTransport:
    def __init__(self, mcp):
        self.mcp = mcp
        self.legacy = mcp.streamable_http_app()
        self.verifier = DatabaseTokenVerifier()

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.legacy(scope, receive, send)
        if scope['path'].rstrip('/') == '/ai/mcp':
            raw_headers = dict(scope.get('headers') or ())
            auth_val = raw_headers.get(b'authorization', b'').decode('latin-1').strip()
            if not auth_val.lower().startswith('bearer ') or not auth_val[7:].strip():
                logger.info(
                    "mcp_401 method=%s ua=%s accept=%s ct=%s origin=%s proto=%s auth_scheme=%s",
                    scope.get('method'),
                    raw_headers.get(b'user-agent', b'').decode('latin-1')[:80],
                    raw_headers.get(b'accept', b'').decode('latin-1')[:80],
                    raw_headers.get(b'content-type', b'').decode('latin-1')[:60],
                    raw_headers.get(b'origin', b'').decode('latin-1')[:80],
                    raw_headers.get(b'mcp-protocol-version', b'').decode('latin-1')[:32],
                    auth_val.split(' ', 1)[0] if auth_val else 'none',
                )
                # RFC 6750 §3.1: omit error="invalid_token" when client sends no credentials.
                return await JSONResponse(
                    {'error': 'Authentication required'},
                    status_code=401,
                    headers={
                        'Cache-Control': 'no-store',
                        'WWW-Authenticate': WWW_AUTH_CHALLENGE,
                    },
                )(scope, receive, send)
        if scope['method'] != 'POST' or scope['path'].rstrip('/') != '/ai/mcp':
            return await self.legacy(scope, receive, send)
        request = Request(scope, receive)
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > 1048576:
                return await Response(status_code=413)(scope, receive, send)
            chunks.append(chunk)
        body = b''.join(chunks)
        try:
            rpc = json.loads(body)
        except (ValueError, UnicodeError):
            return await JSONResponse({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}})(scope, receive, send)
        method = rpc.get('method') if isinstance(rpc, dict) else None
        new = isinstance(method, str) and method in {'server/discover', 'events/list', 'events/subscribe', 'events/unsubscribe'} or request.headers.get('mcp-protocol-version') == VERSION
        if not new:
            received = False
            async def replay():
                nonlocal received
                if not received:
                    received = True
                    return {'type': 'http.request', 'body': body, 'more_body': False}
                return await receive()
            return await self.legacy(scope, replay, send)
        # Same host/origin boundary as the existing SDK transport.
        from mcp_app import ALLOWED_HOSTS, ALLOWED_ORIGINS
        host = request.headers.get('host', '')
        origin = request.headers.get('origin')
        if host not in set(ALLOWED_HOSTS) or origin and origin not in set(ALLOWED_ORIGINS):
            return await Response(status_code=403)(scope, receive, send)
        authorization = request.headers.get('authorization', '')
        token = await self.verifier.verify_token(authorization[7:]) if authorization.lower().startswith('bearer ') else None
        if not token or 'ai.read' not in token.scopes:
            return await JSONResponse({'error': 'Authentication required'}, status_code=401,
                headers={'Cache-Control': 'no-store', 'WWW-Authenticate': WWW_AUTH_CHALLENGE})(scope, receive, send)
        if not isinstance(rpc, dict) or rpc.get('jsonrpc') != '2.0' or not isinstance(method, str):
            result = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid request'}}
        else:
            result = {'jsonrpc': '2.0', 'id': rpc.get('id')}
            context = auth_context_var.set(AuthenticatedUser(token))
            try:
                params = rpc.get('params', {})
                if not isinstance(params, dict):
                    raise ValueError('params must be an object')
                if method == 'server/discover':
                    value = {'resultType': 'complete', 'supportedVersions': [VERSION],
                             'serverInfo': {'name': 'NEX11 AI Manager', 'version': '2.0.0'},
                             'capabilities': {'tools': {}, 'events': {}}, 'instructions': self.mcp.instructions}
                elif method == 'initialize':
                    value = {'protocolVersion': VERSION, 'serverInfo': {'name': 'NEX11 AI Manager', 'version': '2.0.0'},
                             'capabilities': {'tools': {}, 'events': {}}, 'instructions': self.mcp.instructions}
                elif method == 'events/list':
                    if params.get('cursor'):
                        raise ValueError('Unknown cursor')
                    value = mcp_events.definitions()
                elif method == 'events/subscribe':
                    rate('event_subscribe', 60)
                    value = await run_in_threadpool(mcp_events.subscribe, (token.client_id, token.subject), params)
                elif method == 'events/unsubscribe':
                    value = await run_in_threadpool(mcp_events.unsubscribe, (token.client_id, token.subject), params)
                elif method == 'tools/list':
                    value = {'tools': [tool.model_dump(by_alias=True, exclude_none=True) for tool in await self.mcp.list_tools()]}
                elif method == 'tools/call':
                    try:
                        called = await self.mcp.call_tool(params['name'], params.get('arguments', {}))
                        if isinstance(called, tuple):
                            content, structured = called
                            value = {'content': [item.model_dump(by_alias=True, exclude_none=True) for item in content], 'structuredContent': structured, 'isError': False}
                        elif isinstance(called, dict):
                            value = {'content': [{'type': 'text', 'text': json.dumps(called, ensure_ascii=False)}], 'structuredContent': called, 'isError': False}
                        else:
                            value = {'content': [item.model_dump(by_alias=True, exclude_none=True) for item in called], 'isError': False}
                    except Exception as exc:
                        value = {'content': [{'type': 'text', 'text': str(exc)}], 'isError': True}
                elif method == 'ping' or method.startswith('notifications/'):
                    value = {}
                else:
                    value = None
                    result['error'] = {'code': -32601, 'message': 'Method not found'}
                if 'error' not in result:
                    result['result'] = value
            except HTTPException as exc:
                return await JSONResponse({'error': exc.detail}, status_code=exc.status_code, headers=exc.headers)(scope, receive, send)
            except mcp_events.CallbackError as exc:
                result['error'] = {'code': -32015, 'message': 'CallbackEndpointError', 'data': {'reason': exc.reason}}
            except (ValueError, KeyError, TypeError):
                result['error'] = {'code': -32602, 'message': 'Invalid parameters or unavailable authorization'}
            finally:
                auth_context_var.reset(context)
            if 'id' not in rpc:
                return await Response(status_code=202)(scope, receive, send)
        return await JSONResponse(result, headers={'Cache-Control': 'no-store'})(scope, receive, send)
