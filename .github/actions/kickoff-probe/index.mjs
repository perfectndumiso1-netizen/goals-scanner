import {spawn} from 'node:child_process';
import {writeFile, mkdir, appendFile} from 'node:fs/promises';
import path from 'node:path';
import readline from 'node:readline';
import {fileURLToPath} from 'node:url';

export function safeReport(report = {}) {
  const result = {};
  for (const key of ['credential_present', 'authenticated', 'factual_data_verified', 'public_fallback_enabled']) {
    result[key] = report[key] === true;
  }
  for (const key of ['provider_requests', 'request_ceiling', 'league_records_received', 'last_http_status']) {
    if (Number.isInteger(report[key]) && report[key] >= 0 && report[key] <= 599) result[key] = report[key];
  }
  if (report.rate_observation && typeof report.rate_observation === 'object') {
    result.rate_observation = {};
    for (const key of ['daily_limit', 'daily_remaining', 'daily_reset', 'minute_limit', 'minute_remaining', 'minute_reset', 'received_at', 'expected_daily_reset', 'server_date']) {
      const value = report.rate_observation[key];
      result.rate_observation[key] = Number.isSafeInteger(value) && value >= 0 && value < 1e13 ? value : null;
    }
  }
  result.status = ['verified', 'blocked'].includes(report.status) ? report.status : 'blocked';
  if (typeof report.reason === 'string' && /^[a-z_]{1,80}$/.test(report.reason)) result.reason = report.reason;
  if (typeof report.guard_diagnostic === 'string' && /^[A-Za-z0-9 ;/._-]{1,200}$/.test(report.guard_diagnostic)) {
    result.guard_diagnostic = report.guard_diagnostic;
  }
  return result;
}

export function validateSnapshot(state, env) {
  const allowed = ['schema', 'namespace', 'kickoff_api', 'last_run_id', 'last_run_attempt'];
  const bookAllowed = ['version', 'utc_date', 'requests', 'remaining', 'minute', 'after', 'pending',
    'cache', 'verified_date', 'month', 'monthly_remaining'];
  if (!state || Object.keys(state).some(k => !allowed.includes(k)) || state.schema !== 1 ||
      state.namespace !== `kickoff-free-v1-${env.GITHUB_REPOSITORY_ID}-` ||
      state.last_run_id !== env.GITHUB_RUN_ID || state.last_run_attempt !== env.GITHUB_RUN_ATTEMPT ||
      !state.kickoff_api || Object.keys(state.kickoff_api).some(k => !bookAllowed.includes(k)) ||
      state.kickoff_api.version !== 1 || typeof state.kickoff_api.pending !== 'boolean' ||
      !Number.isInteger(state.kickoff_api.requests) || state.kickoff_api.requests < 0 || state.kickoff_api.requests > 100 ||
      !state.kickoff_api.cache || Object.keys(state.kickoff_api.cache).length !== 0 ||
      Buffer.byteLength(JSON.stringify(state)) > 65536) throw new Error('Unsafe checkpoint');
}

// The injected uploader is the official Actions artifact client. A Boolean local
// write is NOT an acknowledgement: Python receives ACK only after remote commit.
export async function runHost(upload, env = process.env, spawnProcess = spawn) {
  const directory = path.resolve('tmp/kickoff-probe/checkpoint');
  await mkdir(directory, {recursive: true});
  const stateFile = path.join(directory, 'state.json');
  const prefix = `kickoff-free-v1-${env.GITHUB_REPOSITORY_ID}-${env.GITHUB_RUN_ID}-${env.GITHUB_RUN_ATTEMPT}-`;
  const child = spawnProcess('python', ['-m', 'scripts.kickoff_probe'], {env, stdio: ['pipe', 'pipe', 'pipe']});
  child.stderr.resume(); // Never forward Python exceptions, raw provider text or signed URLs.
  let sequence = 0, lastState = null, report = null, failed = false;
  child.stdin.on('error', () => { failed = true; });
  const publish = async name => {
    await writeFile(stateFile, JSON.stringify(lastState) + '\n', {mode: 0o600});
    const receipt = await upload(name, [stateFile], directory, {retentionDays: 90, compressionLevel: 9});
    if (!Number.isSafeInteger(receipt?.id) || receipt.id <= 0) throw new Error('No artifact receipt');
  };
  let chain = Promise.resolve();
  const lines = readline.createInterface({input: child.stdout});
  lines.on('line', line => {
    chain = chain.then(async () => {
      if (failed) return;
      if (Buffer.byteLength(line) > 131072) throw new Error('Protocol size');
      const message = JSON.parse(line);
      if (message.event === 'checkpoint') {
        if (message.sequence !== sequence + 1) throw new Error('Protocol order');
        validateSnapshot(message.state, env);
        lastState = message.state; sequence = message.sequence;
        await publish(prefix + String(sequence).padStart(2, '0'));
        child.stdin.write(`ACK:${sequence}\n`);
      } else if (message.event === 'result' && !report) {
        report = safeReport(message.report);
      } else throw new Error('Protocol event');
    }).catch(() => {
      failed = true;
      child.stdin.end('NO\n');
    });
  });
  const code = await new Promise(resolve => {
    child.on('error', () => resolve(1));
    child.on('close', (code, signal) => resolve(signal ? 1 : code));
  });
  await chain;
  let finalAcknowledged = false;
  if (lastState) {
    try { await publish(prefix + 'final'); finalAcknowledged = true; } catch { failed = true; }
  }
  report = safeReport(report || {});
  if (failed || !finalAcknowledged || code !== 0 || lastState?.kickoff_api?.pending !== false ||
      report.provider_requests !== 2 || !report.authenticated || !report.factual_data_verified) {
    report.status = 'blocked';
    if (failed || !finalAcknowledged) report.reason = 'durable_checkpoint_incomplete';
  }
  const text = JSON.stringify(report);
  console.log(`::${report.status === 'verified' ? 'notice' : 'warning'} title=KickoffAPI live verification::${text}`);
  if (env.GITHUB_STEP_SUMMARY) await appendFile(env.GITHUB_STEP_SUMMARY,
    '## KickoffAPI authenticated read-only test\n\n```json\n' + text + '\n```\n\n' +
    'Maximum two provider requests; no retries, models, publishing or public fallback. ' +
    'A league reference response does not verify PSL coverage, standings or match statistics.\n');
  return report.status === 'verified' ? 0 : 1;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const {default: artifact} = await import('@actions/artifact');
    process.exitCode = await runHost(artifact.uploadArtifact.bind(artifact));
  } catch {
    console.log('::error title=KickoffAPI verification::Host unavailable; no successful test claimed.');
    process.exitCode = 1;
  }
}
