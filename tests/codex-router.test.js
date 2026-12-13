import assert from 'node:assert/strict'
import test from 'node:test'
import { buildInvocation, main, parseArgs, routeTask, tiers } from '../codex-router.mjs'

const cases = [
  ['Fix a typo in README.md', 'quick'],
  ['Adjust padding in src/components/Header.tsx', 'quick'],
  ['Change button label in src/components/Header.tsx', 'quick'],
  ['Fix a typo', 'standard'],
  ['Add a project card to the homepage', 'standard'],
  ['Change the label and add behavior in src/components/Header.tsx', 'standard'],
  ['Fix a typo in README.md and add tests', 'standard'],
  ['Update copy in src/data/profile.ts to change career dates', 'standard'],
  ['Fix a typo in README.md, add a project card', 'standard'],
  ['Update copy in src/data/profile.ts to change a leadership claim', 'standard'],
  ['Change text in README.md about my job title', 'standard'],
  ['Adjust padding in Header.tsx without changing the architecture', 'quick'],
  ['Debug hydration without changing the architecture', 'deep'],
  ['Fix a race condition without changing the architecture', 'expert'],
  ['Audit the SEO metadata for every route', 'deep'],
  ['Fix the contact form submission bug', 'deep'],
  ['Optimize rendering performance of Dashboard', 'deep'],
  ['Investigate duplicate analytics events', 'deep'],
  ['Fix a CSP issue in public/_headers', 'expert'],
  ['Redesign authentication architecture', 'expert'],
  ['Fix a typo in README.md and audit security', 'expert'],
  ['Investigate a race condition', 'expert'],
]

for (const [prompt, tier] of cases) {
  test(`routes "${prompt}" to ${tier}`, () => assert.equal(routeTask(prompt).tier, tier))
}

test('blank tasks and invalid options fail', () => {
  assert.throws(() => routeTask(' '))
  assert.throws(() => parseArgs(['--tier', 'invalid', 'task']))
  assert.throws(() => parseArgs(['--tier']))
  assert.throws(() => parseArgs(['--unexpected']))
  assert.throws(() => buildInvocation(parseArgs([])))
})

test('override and exec preserve the entire task as one argument', () => {
  const prompt = 'Fix `README.md`; echo "$(whoami)"'
  const invocation = buildInvocation(parseArgs(['--exec', '--tier', 'expert', prompt]))
  assert.equal(invocation.route.tier, 'expert')
  assert.deepEqual(invocation.args, [
    'exec', '--model', tiers.expert.model,
    '-c', `model_reasoning_effort="${tiers.expert.effort}"`, '--', prompt,
  ])
})

test('dry run never launches Codex', () => {
  assert.equal(main(['--dry-run', 'Fix a typo in README.md'], () => {
    assert.fail('unexpected child process')
  }), 0)
})

test('interactive invocation preserves environment and child exit status', () => {
  const result = main(['--', 'Add a feature'], (cmd, args, options) => {
    assert.equal(cmd, 'codex')
    assert.deepEqual(args, ['--model', tiers.standard.model, '-c', `model_reasoning_effort="${tiers.standard.effort}"`, '--', 'Add a feature'])
    assert.equal(options.cwd, process.cwd())
    assert.equal(options.shell, false)
    assert.equal(options.stdio, 'inherit')
    assert.equal(options.env, undefined)
    return { status: 7 }
  })
  assert.equal(result, 7)
})

test('returns failure when Codex is unavailable', () => {
  assert.equal(main(['Add a feature'], () => ({ error: new Error('ENOENT') })), 1)
})

