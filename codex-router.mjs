import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'

const standardModel = 'gpt-6.2-sol'

export const tiers = Object.freeze({
  quick: Object.freeze({ model: 'gpt-6-luna', effort: 'low' }),
  standard: Object.freeze({ model: standardModel, effort: 'medium' }),
  deep: Object.freeze({ model: standardModel, effort: 'high' }),
  expert: Object.freeze({ model: 'gpt-6.2-astra', effort: 'medium' }),
})

// Risk and scope take precedence over cheap mechanical edits. Unknown or
// ambiguous tasks stay on Sol rather than being silently down-routed.
export function routeTask(prompt) {
  const p = prompt.trim().toLowerCase()
  if (!p) throw new Error('A non-empty task is required.')
  const select = (tier, reason) => ({ tier, ...tiers[tier], reason })

  // Ignore only an explicit preservation clause. Other risks in the prompt still count.
  const scope = p.replace(/\bwithout (?:changing|altering|modifying) (?:the |our )?(?:existing )?architecture\b/g, '')

  if (/\b(security|vulnerabilit\w*|xss|csp|content.security.policy|secrets?|credentials?|authentication|authorization|privacy|data loss|production incident|race condition|architecture|architectural|migration|migrat\w*|cross.service)\b/.test(scope)) {
    return select('expert', 'Sensitive or architectural work')
  }

  if (/\b(audit|redesign|refactor|regression|debug|investigat\w*|diagnos\w*|performance|optimi[sz]\w*|accessibility|a11y|seo|structured data|canonical|redirects?|analytics|tracking|contact form|deploy\w*|ci\/cd|hydration|entire|across|all pages|all routes|all components)\b/.test(scope)) {
    return select('deep', 'Higher scope, cross-cutting behavior, or diagnosis')
  }

  // Only downgrade explicitly narrow, mechanical edits with a clear target.
  const singleEdit = /^(?:please\s+)?(?:fix (?:a |the )?typo|correct (?:a |the )?spelling|update (?:the )?(?:copy|text|label)|change (?:the )?(?:button |link )?(?:label|text)|adjust (?:the )?(?:padding|margin|spacing)|rename (?:a |the )?local variable)\b/.test(p)
  const broadOrUnclear = /[,;\n]|\b(and|also|then|every|all|multiple|throughout|new|logic|behavior|tests?|routes?|api|dependencies|dates?|figures?|metrics?|contact|forms?)\b/.test(p)
  const namedTarget = /\b(?:readme\.md|\S+\.(?:astro|[jt]sx?|css|scss|md|mdx|html|py|go|rs|java|swift|vue|svelte|json|ya?ml|toml)\b)/.test(p)
  const sensitiveCopy = /\b(?:resume|career|salary|bios?|biography|titles?|work history|employment|experience|roles?|achievements?|accomplishments?|claims?|leadership|promotions?|employers?)\b|résumé/.test(p)
  if (singleEdit && namedTarget && !broadOrUnclear && !sensitiveCopy && p.length <= 220) {
    return select('quick', 'Clearly scoped mechanical edit')
  }

  return select('standard', 'General implementation or uncertain scope')
}

export function parseArgs(args) {
  let dryRun = false
  let tier
  let exec = false
  let help = false
  let i = 0
  while (i < args.length) {
    const a = args[i]
    if (a === '--') { i++; break }
    if (a === '--dry-run') dryRun = true
    else if (a === '--exec') exec = true
    else if (a === '--help' || a === '-h') help = true
    else if (a === '--tier') {
      tier = args[++i]
      if (!Object.hasOwn(tiers, tier)) throw new Error('Use --tier quick|standard|deep|expert.')
    } else if (a.startsWith('-')) throw new Error(`Unknown option: ${a}. Use -- before a task starting with "-".`)
    else break
    i++
  }
  return { dryRun, tier, exec, help, prompt: args.slice(i).join(' ').trim() }
}

export function buildInvocation(options) {
  if (!options.prompt) throw new Error('A non-empty task is required.')
  const route = options.tier
    ? { tier: options.tier, ...tiers[options.tier], reason: 'Explicit tier override' }
    : routeTask(options.prompt)
  const args = [
    ...(options.exec ? ['exec'] : []),
    '--model', route.model,
    '-c', `model_reasoning_effort="${route.effort}"`,
    '--',
    options.prompt,
  ]
  return { route, args }
}

const usage = `Usage: codex-auto [--dry-run] [--exec] [--tier quick|standard|deep|expert] "task"
  Default: interactive Codex session.
  --dry-run  print routing decision without invoking Codex
  --exec     run non-interactively
  --tier     override automatic selection
  --help     show usage
`

export function main(argv = process.argv.slice(2), run = spawnSync) {
  try {
    const options = parseArgs(argv)
    if (options.help) { console.log(usage); return 0 }
    const { route, args } = buildInvocation(options)
    console.error(`[codex-router] ${route.tier}: ${route.model} / ${route.effort} — ${route.reason}`)
    if (options.dryRun) return 0
    // No shell interpolation; preserve current user auth, permissions and config.
    const result = run('codex', args, { cwd: process.cwd(), stdio: 'inherit', shell: false })
    if (result.error) throw result.error
    if (result.signal) { console.error(`Codex terminated by ${result.signal}`); return 1 }
    return result.status ?? 1
  } catch (error) {
    console.error(`[codex-router] ${error.message}`)
    return 1
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exitCode = main()
}

