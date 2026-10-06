"""Version-bound OpenClaw 2026.9.8 repair; run with --apply using sudo.

Synthetic plugin approvals must validate their signed active run identity rather
than inherit a completed transport request's lifetime. All other checks remain.
"""
import argparse
import json
import pathlib
import shutil
import subprocess
from datetime import datetime, timezone

TARGET = pathlib.Path('/usr/lib/node_modules/openclaw/dist/server-plugin-in-process-dispatch-B5twfTO5.mjs')
OLD = 'options?.hasCurrentClientAuthority ?? (operatorRunAuthority && !useScopedClient ? void 0 : scope?.hasCurrentClientAuthority)'
NEW = 'resolvePluginApprovalClientAuthority(method, options, useScopedClient, context, readInProcessAgentRuntimeIdentity(options), operatorRunAuthority, scope)'
HELPER = '''function resolvePluginApprovalClientAuthority(method, options, useScopedClient, context, runtimeIdentity, operatorRunAuthority, scope) {
\tif (options?.hasCurrentClientAuthority) return options.hasCurrentClientAuthority;
\tif (!useScopedClient && runtimeIdentity && (method === "plugin.approval.request" || method === "plugin.approval.waitDecision")) {
\t\treturn () => context.validateAgentRuntimeApprovalAuthority?.(runtimeIdentity) === true;
\t}
\treturn operatorRunAuthority && !useScopedClient ? void 0 : scope?.hasCurrentClientAuthority;
}
'''


def repaired(source):
    if HELPER in source and NEW in source:
        return source
    if source.count(OLD) != 1 or source.count('function resolveInProcessGatewayDispatch(') != 1:
        raise RuntimeError('Unexpected OpenClaw build; refusing to patch')
    return source.replace(OLD, NEW).replace('function resolveInProcessGatewayDispatch(', HELPER + 'function resolveInProcessGatewayDispatch(', 1)


def verify(source):
    assert HELPER in source and NEW in source
    script = HELPER + '''
const assert = require('node:assert/strict');
const stale = () => false;
const live = () => true;
const identity = {};
let active = true;
const context = {validateAgentRuntimeApprovalAuthority: i => i === identity && active};
const scope = {hasCurrentClientAuthority: stale};
const resolve = (method, options={}, scoped=false, ctx=context, id=identity, operator=undefined) =>
 resolvePluginApprovalClientAuthority(method, options, scoped, ctx, id, operator, scope);
for (const method of ['plugin.approval.request', 'plugin.approval.waitDecision']) {
 const authority = resolve(method);
 assert.equal(authority(), true); // completed transport, active signed run
 active = false;
 assert.equal(authority(), false); // revocation remains effective
 active = true;
 assert.equal(resolve(method, {hasCurrentClientAuthority: stale})(), false);
 assert.equal(resolve(method, {}, true)(), false);
 assert.equal(resolve(method, {}, false, {})(), false);
 assert.equal(resolve(method, {}, false, context, null)(), false);
}
assert.equal(resolve('config.patch')(), false);
assert.equal(resolve('config.patch', {}, false, context, identity, {}) , undefined);
assert.equal(resolve('plugin.approval.request', {hasCurrentClientAuthority: live}), live);
console.log('15 authority regression assertions passed');
'''
    # Exercise the actual installed resolver with an isolated request scope.
    start = source.index('function resolveInProcessGatewayDispatch(')
    end = source.index('/** Authorizes a sessionless agent execution', start)
    resolver = source[start:end]
    integration = '''
const vm = require('node:vm');
const sandbox = {
 readOperatorToolGatewayAuthority: () => undefined,
 getPluginRuntimeGatewayRequestScope: () => ({context, hasCurrentClientAuthority: stale}),
 getGatewayToolCallerIdentity: () => undefined,
 captureGatewayToolCallerAssertion: () => undefined,
 resolveGatewayOperatorRoleActor: () => undefined,
 getInProcessGatewayRequestContext: () => context,
 resolveInProcessGatewaySyntheticScopes: () => ['operator.approvals'],
 createSyntheticPluginRuntimeClient: () => ({connect: {}, internal: {}}),
 projectPluginRuntimeClientExecution: ({client}) => client,
 readInProcessAgentRuntimeIdentity: options => options.testIdentity,
 mergePluginRuntimeClientInternal: client => client,
 readInProcessSubagentResume: () => undefined
};
vm.createContext(sandbox);
vm.runInContext(RESOLVER_SOURCE, sandbox);
const options = {forceSyntheticClient: true, testIdentity: identity};
const result = sandbox.resolveInProcessGatewayDispatch('plugin.approval.request', {}, options);
assert.equal(result.hasCurrentClientAuthority(), true);
active = false;
assert.equal(result.hasCurrentClientAuthority(), false);
active = true;
const other = sandbox.resolveInProcessGatewayDispatch('config.patch', {}, options);
assert.equal(other.hasCurrentClientAuthority(), false);
console.log('3 actual dispatch resolver integration assertions passed');
'''.replace('RESOLVER_SOURCE', json.dumps(HELPER + resolver))
    subprocess.run(['node', '-e', script + integration], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    original = TARGET.read_text()
    updated = repaired(original)
    verify(updated)
    if args.apply and updated != original:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        backup = TARGET.with_name(TARGET.name + '.backup-' + stamp)
        shutil.copy2(TARGET, backup)
        TARGET.write_text(updated)
        print('Backup:', backup)
    subprocess.run(['node', '--check', str(TARGET)], check=True)
