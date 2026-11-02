import {test} from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {PassThrough} from 'node:stream';
import {safeReport, validateSnapshot, runHost} from './index.mjs';

const env = {GITHUB_REPOSITORY_ID: '123', GITHUB_RUN_ID: '200', GITHUB_RUN_ATTEMPT: '1'};
const snapshot = (requests = 0, pending = false) => ({schema: 1, namespace: 'kickoff-free-v1-123-',
  last_run_id: '200', last_run_attempt: '1', kickoff_api: {version: 1, requests, pending, cache: {}}});

test('sanitize output and refuse raw payloads/credential fields', () => {
  const result = safeReport({status: 'verified', secret: 'placeholder-private', guard_diagnostic: 'bad\n::error::oops'});
  assert.equal(result.secret, undefined);
  assert.equal(result.guard_diagnostic, undefined);
  assert.throws(() => validateSnapshot({...snapshot(), secret: 'placeholder-private'}, env));
  assert.throws(() => validateSnapshot({...snapshot(), namespace: 'foreign'}, env));
  const state = snapshot(); state.kickoff_api.cache = {payload: 'no reference data'};
  assert.throws(() => validateSnapshot(state, env));
});

function simulate(order) {
  return () => {
    const child = new EventEmitter();
    child.stdin = new PassThrough(); child.stdout = new PassThrough(); child.stderr = new PassThrough();
    const states = [snapshot(), snapshot(1, true), snapshot(1), snapshot(2, true), snapshot(2)];
    let index = 0;
    const next = () => child.stdout.write(JSON.stringify({event: 'checkpoint', sequence: index + 1, state: states[index]}) + '\n');
    const end = code => {
      child.stdout.end(JSON.stringify({event: 'result', report: {status: code === 0 ? 'verified' : 'blocked',
        credential_present: true, authenticated: code === 0, factual_data_verified: code === 0,
        provider_requests: code === 0 ? 2 : 0, request_ceiling: 2, league_records_received: code === 0 ? 1 : 0,
        public_fallback_enabled: false}}) + '\n');
      setImmediate(() => child.emit('close', code));
    };
    child.stdin.on('data', chunk => {
      const text = chunk.toString().trim(); order.push(text);
      if (text === 'NO') return end(1);
      assert.equal(text, `ACK:${index + 1}`);
      if (++index < states.length) next(); else end(0);
    });
    queueMicrotask(next);
    return child;
  };
}

test('physical continuation ACK follows remote artifact receipt, final receipt required', async () => {
  const order = [];
  const upload = async name => {
    order.push('upload:' + name.split('-').at(-1));
    await new Promise(resolve => setImmediate(resolve));
    order.push('receipt'); return {id: 123};
  };
  assert.equal(await runHost(upload, env, simulate(order)), 0);
  assert.deepEqual(order.slice(0, 3), ['upload:01', 'receipt', 'ACK:1']);
  assert.equal(order.filter(x => x.startsWith('ACK')).length, 5);
  assert.deepEqual(order.slice(-2), ['upload:final', 'receipt']);
});

test('failed reservation receipt sends NO, never ACKs the physical request', async () => {
  const order = []; let count = 0;
  const upload = async () => { if (++count === 2) throw new Error('placeholder-private'); return {id: 10}; };
  assert.equal(await runHost(upload, env, simulate(order)), 1);
  assert.deepEqual(order, ['ACK:1', 'NO']);
});

test('missing final receipt cannot report a successful verification', async () => {
  const order = [];
  const upload = async name => { if (name.endsWith('-final')) return {}; return {id: 1}; };
  assert.equal(await runHost(upload, env, simulate(order)), 1);
});
