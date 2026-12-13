import { appendFileSync, existsSync, mkdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { routeTask } from './codex-router.mjs'

const log = join(dirname(fileURLToPath(import.meta.url)), 'usage.jsonl')
const cap = 5 * 1024 * 1024
const ids = ['model', 'session_id', 'turn_id', 'agent_id', 'agent_type', 'status']
function record(input) {
  const event = input.hook_event_name
  if (!['UserPromptSubmit', 'PostModelRequest'].includes(event)) return
  const entry = { timestamp: new Date().toISOString(), event }
  for (const key of ids) if (typeof input[key] === 'string') entry[key] = input[key].slice(0, 200)
  if (event === 'UserPromptSubmit' && typeof input.prompt === 'string' && input.prompt.trim()) {
    const { tier, model, effort } = routeTask(input.prompt)
    entry.recommended = { tier, model, effort }
  }
  if (event === 'PostModelRequest' && input.token_usage && typeof input.token_usage === 'object') {
    const counts = {}
    for (const key of ['input_tokens', 'output_tokens', 'cached_input_tokens', 'reasoning_output_tokens', 'total_tokens']) {
      const value = input.token_usage[key]
      if (Number.isFinite(value) && value >= 0) counts[key] = value
    }
    entry.tokens = counts
  }
  // No prompt text, paths, error text, tool output, or credentials.
  mkdirSync(dirname(log), { recursive: true, mode: 0o700 })
  if (existsSync(log) && statSync(log).size >= cap) return
  appendFileSync(log, JSON.stringify(entry) + '\n', { mode: 0o600 })
}
function report() {
  if (!existsSync(log)) { console.log('No usage yet. Trust the hooks and run a new Codex task.'); return }
  const rows = readFileSync(log, 'utf8').split('\n').flatMap(line => {
    try { return [JSON.parse(line)] } catch { return [] }
  })
  const perModel = new Map()
  const recommendations = new Map()
  for (const row of rows) {
    if (row.event === 'UserPromptSubmit') {
      if (row.recommended && row.model) {
        const key = row.recommended.model + ' → ' + row.model
        recommendations.set(key, (recommendations.get(key) || 0) + 1)
      }
      continue
    }
    if (row.event !== 'PostModelRequest') continue
    const key = row.model || 'unknown'
    const stats = perModel.get(key) || { model: key, attempts: 0, failed: 0, agentTagged: 0, input: 0, output: 0, cached: 0, reasoning: 0, withCounts: 0 }
    stats.attempts++
    if (row.status === 'failed') stats.failed++
    if (row.agent_id || row.agent_type) stats.agentTagged++
    if (Number.isFinite(row.tokens?.input_tokens) && Number.isFinite(row.tokens?.output_tokens)) stats.withCounts++
    stats.input += row.tokens?.input_tokens || 0
    stats.output += row.tokens?.output_tokens || 0
    stats.cached += row.tokens?.cached_input_tokens || 0
    stats.reasoning += row.tokens?.reasoning_output_tokens || 0
    perModel.set(key, stats)
  }
  console.table([...perModel.values()])
  console.table([...recommendations].map(([models, turns]) => ({ recommended_to_active: models, turns })))
  console.log('Counts are per request attempt, not billing totals; agentTagged counts requests carrying agent metadata; cached/reasoning counts may be subsets. Missing counts are not zero usage.')
  if (statSync(log).size >= cap) console.log('Log reached 5 MiB; archive or remove usage.jsonl to resume logging.')
}
if (process.argv[2] === '--report') report()
else {
  // Diagnostic hooks must never block or inject context into a model request.
  try { record(JSON.parse(readFileSync(0, 'utf8'))) } catch { /* no output */ }
}
