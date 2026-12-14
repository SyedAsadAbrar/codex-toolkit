import { appendFileSync, existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { createHmac, randomBytes } from 'node:crypto'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { routeTask } from './codex-router.mjs'

const directory = dirname(fileURLToPath(import.meta.url))
const log = join(directory, 'usage.jsonl')
const keyPath = join(directory, 'usage-fingerprint.key')
const cap = 5 * 1024 * 1024
const ids = ['model', 'session_id', 'turn_id', 'agent_id', 'agent_type', 'status']
const events = ['UserPromptSubmit', 'PostModelRequest', 'PostToolUse']
const categories = ['read', 'test', 'check', 'edit', 'shell', 'other']
const validCount = value => Number.isFinite(value) && value >= 0
const str = value => typeof value === 'string' && value.length > 0
const tokenKeys = ['input_tokens', 'output_tokens', 'cached_input_tokens', 'reasoning_output_tokens', 'total_tokens']

// Classification is a conservative heuristic: do not execute or parse shell code.
function shellCategory(command) {
  const text = Array.isArray(command) ? command.join(' ') : command
  if (/^\s*(?:npm\s+(?:run\s+)?test\b|(?:pnpm|yarn|bun)\s+(?:run\s+)?test\b|(?:python3?\s+-m\s+)?(?:pytest|unittest)\b|node\s+--test\b|swift\s+test\b|xcodebuild\b[^\n;|&]*\btest\b)/.test(text)) return 'test'
  if (/^\s*(?:xcodebuild\b|swift\s+build\b|(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?:build|lint|typecheck|check)\b|tsc\b|eslint\b|swiftlint\b)/.test(text)) return 'check'
  if (/^\s*(?:cat\b|head\b|tail\b|sed\s+-n\b|rg\b|grep\b|find\b|ls\b|git\s+(?:status|diff|show|log|ls-files)\b)/.test(text)) return 'read'
  return 'shell'
}

function stable(value) {
  if (Array.isArray(value)) return value.map(stable)
  if (value && typeof value === 'object') return Object.fromEntries(Object.keys(value).sort().map(k => [k, stable(value[k])]))
  return value
}

// A private local HMAC key prevents offline guessing of commands from a shared log.
// Scope fingerprints to one session and working directory, never store raw inputs.
function fingerprint(input, value, toolName) {
  if (!str(input.session_id)) return undefined
  try {
    if (!existsSync(keyPath)) {
      try { writeFileSync(keyPath, randomBytes(32), { flag: 'wx', mode: 0o600 }) }
      catch (error) { if (error.code !== 'EEXIST') return undefined }
    }
    const key = readFileSync(keyPath)
    if (key.length !== 32) return undefined
    const cwd = input.tool_input?.workdir ?? input.tool_input?.cwd ?? input.cwd ?? null
    return createHmac('sha256', key).update(JSON.stringify([input.session_id, cwd, toolName, stable(value)])).digest('hex')
  } catch { return undefined }
}

function toolMetadata(input) {
  const name = input.tool_name
  const args = input.tool_input
  const command = args?.command
  // Canonical Bash and older/local aliases. No tool result or arbitrary MCP name is stored.
  if (['Bash', 'exec_command', 'shell_command'].includes(name)) {
    const hasCommand = str(command) || (Array.isArray(command) && command.length > 0 && command.every(str))
    return { category: hasCommand ? shellCategory(command) : 'shell', kind: 'shell',
      fingerprint: hasCommand ? fingerprint(input, command, 'Bash') : undefined }
  }
  if (name === 'apply_patch') return { category: 'edit' }
  if (typeof name === 'string' && /(?:^|__)(?:read_file|read)$/.test(name) &&
      (str(args?.path) || str(args?.file_path))) {
    return { category: 'read', kind: 'read', fingerprint: fingerprint(input, args, name) }
  }
  return { category: 'other' }
}

function record(input) {
  const event = input.hook_event_name
  if (!events.includes(event)) return
  mkdirSync(directory, { recursive: true, mode: 0o700 })
  if (existsSync(log) && statSync(log).size >= cap) return
  const entry = { timestamp: new Date().toISOString(), event }
  for (const key of ids) if (str(input[key])) entry[key] = input[key].slice(0, 200)
  if (event === 'UserPromptSubmit' && str(input.prompt) && input.prompt.trim()) {
    const { tier, model, effort } = routeTask(input.prompt)
    entry.recommended = { tier, model, effort }
  }
  if (event === 'PostModelRequest' && input.token_usage && typeof input.token_usage === 'object') {
    entry.tokens = {}
    for (const key of tokenKeys) if (validCount(input.token_usage[key])) entry.tokens[key] = input.token_usage[key]
  }
  if (event === 'PostToolUse') {
    if (str(input.tool_use_id)) entry.tool_use_id = input.tool_use_id.slice(0, 200)
    entry.tool = toolMetadata(input)
  }
  // No prompt text, source paths, command/argument text, error text, results, or credentials.
  appendFileSync(log, JSON.stringify(entry) + '\n', { mode: 0o600 })
}

function loadRows() {
  if (!existsSync(log)) return []
  return readFileSync(log, 'utf8').split('\n').flatMap(line => {
    try {
      const row = JSON.parse(line)
      return row && events.includes(row.event) ? [row] : []
    } catch { return [] }
  })
}

function summarize(rows) {
  const s = { prompts: 0, turns: 0, attempts: 0, failed: 0, cancelled: 0, agentTagged: 0, agentsObserved: 0,
    input: 0, output: 0, cached: 0, reasoning: 0, uncachedInput: 0, withCounts: 0, withCacheCounts: 0,
    withReasoningCounts: 0, toolsObserved: 0, readLike: 0, testLike: 0, checkLike: 0, edits: 0,
    fingerprinted: 0, repeatShell: 0, repeatRead: 0, repeatVerification: 0, recommendedMismatch: 0, recommendationsObserved: 0 }
  const turns = new Set(), agents = new Set(), models = new Set(), toolIds = new Set(), fingerprints = new Set()
  let first = null, last = null
  for (const row of rows) {
    if (str(row.timestamp)) {
      if (first === null || row.timestamp < first) first = row.timestamp
      if (last === null || row.timestamp > last) last = row.timestamp
    }
    if (str(row.turn_id)) turns.add(row.turn_id)
    if (row.event === 'UserPromptSubmit') {
      s.prompts++
      if (str(row.model) && str(row.recommended?.model)) {
        s.recommendationsObserved++
        if (row.model !== row.recommended.model) s.recommendedMismatch++
      }
      continue
    }
    if (row.event === 'PostModelRequest') {
      s.attempts++
      models.add(row.model || 'unknown')
      if (row.status === 'failed') s.failed++
      if (row.status === 'cancelled') s.cancelled++
      if (row.agent_id || row.agent_type) s.agentTagged++
      if (str(row.agent_id)) agents.add(row.agent_id)
      const t = row.tokens || {}
      for (const [key, field] of [['input_tokens','input'], ['output_tokens','output'], ['cached_input_tokens','cached'], ['reasoning_output_tokens','reasoning']]) {
        if (validCount(t[key])) s[field] += t[key]
      }
      if (validCount(t.input_tokens) && validCount(t.output_tokens)) s.withCounts++
      if (validCount(t.input_tokens) && validCount(t.cached_input_tokens) && t.cached_input_tokens <= t.input_tokens) {
        s.withCacheCounts++
        s.uncachedInput += t.input_tokens - t.cached_input_tokens
      }
      if (validCount(t.reasoning_output_tokens)) s.withReasoningCounts++
      continue
    }
    if (row.event !== 'PostToolUse') continue
    // A duplicate delivery of the same invocation isn't a repeated command.
    if (str(row.tool_use_id)) {
      if (toolIds.has(row.tool_use_id)) continue
      toolIds.add(row.tool_use_id)
    }
    s.toolsObserved++
    const category = categories.includes(row.tool?.category) ? row.tool.category : 'other'
    if (category === 'read') s.readLike++
    if (category === 'test') s.testLike++
    if (category === 'check') s.checkLike++
    if (category === 'edit') s.edits++
    const f = row.tool?.fingerprint
    if (str(f)) {
      s.fingerprinted++
      if (fingerprints.has(f)) {
        if (row.tool.kind === 'shell') s.repeatShell++
        if (category === 'read') s.repeatRead++
        if (category === 'test' || category === 'check') s.repeatVerification++
      }
      fingerprints.add(f)
    }
  }
  return { first, last, models: [...models].sort().join(', '), ...s, turns: turns.size, agentsObserved: agents.size }
}

function groups(rows, field) {
  const map = new Map()
  for (const row of rows) {
    const id = str(row[field]) ? row[field] : null
    if (!map.has(id)) map.set(id, [])
    map.get(id).push(row)
  }
  return map
}

const caveats = [
  'Counts are per observed request attempt, not billing totals. Cache/reasoning counts are subsets. Missing counts are not zero usage.',
  'uncachedInput sums only attempts with valid input and cache counts. Check withCounts and withCacheCounts against attempts.',
  'Tool counts cover supported observed PostToolUse calls only; zero observations do not establish no tool use. Read/test/check categories are heuristics, not file counts or proof of waste.',
  'Repeat counts are additional matching invocations in the selected group, not necessarily redundant (e.g. verification after edits). RepeatRead and repeatVerification can overlap repeatShell. Agent tags and observed IDs may be incomplete.',
  'Session spans can include idle time; use independent timing and correctness checks for an A/B comparison.'
]

function report(args) {
  const json = args.includes('--json')
  args = args.filter(x => x !== '--json')
  if (args[0] === '--help') {
    console.log('codex-usage [--sessions | --session ID | --compare BASELINE_ID TOOLKIT_ID] [--json]')
    return
  }
  const rows = loadRows()
  if (!args.length && !json) {
    if (!rows.length) { console.log('No usage yet. Trust the hooks and run a new Codex task.'); return }
    const perModel = groups(rows.filter(r => r.event === 'PostModelRequest'), 'model')
    console.table([...perModel].map(([model, rs]) => {
      const { attempts, failed, agentTagged, input, output, cached, reasoning, withCounts } = summarize(rs)
      return { model: model || 'unknown', attempts, failed, agentTagged, input, output, cached, reasoning, withCounts }
    }))
    const recommendations = new Map()
    for (const row of rows) if (row.event === 'UserPromptSubmit' && row.recommended && row.model) {
      const key = row.recommended.model + ' → ' + row.model
      recommendations.set(key, (recommendations.get(key) || 0) + 1)
    }
    console.table([...recommendations].map(([models, turns]) => ({ recommended_to_active: models, turns })))
    console.log('Counts are per request attempt, not billing totals; agentTagged counts requests carrying agent metadata; cached/reasoning counts may be subsets. Missing counts are not zero usage.')
    console.log('Use codex-usage --sessions for session IDs and --session ID for per-turn usage and tool observations.')
    if (statSync(log).size >= cap) console.log('Log reached 5 MiB; archive usage.jsonl to resume logging.')
    return
  }
  const sessions = groups(rows, 'session_id')
  const list = [...sessions].map(([sessionId, rs]) => ({ sessionId, ...summarize(rs) }))
    .sort((a, b) => (b.last || '').localeCompare(a.last || ''))
  let data
  if (!args.length || (args[0] === '--sessions' && args.length === 1)) data = { sessions: list }
  else if (args[0] === '--session' && args.length === 2 && sessions.has(args[1])) {
    data = { session: { sessionId: args[1], ...summarize(sessions.get(args[1])) },
      turns: [...groups(sessions.get(args[1]), 'turn_id')].map(([turnId, rs]) => ({ turnId, ...summarize(rs) })) }
  } else if (args[0] === '--compare' && args.length === 3 && args[1] !== args[2] && sessions.has(args[1]) && sessions.has(args[2])) {
    data = { comparison: ['baseline', 'toolkit'].map((arm, i) => ({ arm, sessionId: args[i + 1], ...summarize(sessions.get(args[i + 1])) })) }
  } else {
    console.error('Unknown session or invalid arguments. Use codex-usage --sessions or --help.')
    process.exitCode = 1
    return
  }
  const capped = existsSync(log) && statSync(log).size >= cap
  if (json) console.log(JSON.stringify({ ...data, capped, caveats }, null, 2))
  else {
    // Lists are compact; selected-session detail includes all metrics.
    const compact = ({ sessionId, turnId, models, attempts, withCounts, input, output, uncachedInput, withCacheCounts, toolsObserved, repeatShell }) =>
      ({ id: sessionId ?? turnId ?? '(unattributed)', models, attempts, withCounts, input, output, uncachedInput, withCacheCounts, toolsObserved, repeatShell })
    if (data.sessions) console.table(data.sessions.map(compact))
    if (data.session) {
      console.log('Session:', data.session.sessionId)
      console.table(Object.entries(data.session).filter(([key]) => key !== 'sessionId').map(([metric, value]) => ({ metric, value })))
      console.log('Turns:')
      console.table(data.turns.map(compact))
    }
    if (data.comparison) {
      const [baseline, toolkit] = data.comparison
      console.table(Object.keys(baseline).filter(key => key !== 'arm').map(metric => ({ metric, baseline: baseline[metric], toolkit: toolkit[metric] })))
    }
    for (const note of caveats) console.log(note)
    if (capped) console.log('Log reached 5 MiB; archive usage.jsonl to resume logging.')
  }
}

if (process.argv[2] === '--report') report(process.argv.slice(3))
else {
  // Diagnostic hooks must never block or inject context into a model request.
  try { record(JSON.parse(readFileSync(0, 'utf8'))) } catch { /* no output */ }
}
