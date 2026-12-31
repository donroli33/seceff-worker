import type { EngineInterface as Engine } from 'claude-code'

import type { Choice, Form, Info, Provider } from '../types'
import { getView, setInfo, setView, show, text, tools } from './state'

// Section "Models". tools/providers.py stores the providers and the keys. No key comes into this module.

type Answer = {
  error?: string; ok?: boolean; id?: string; text?: string; cancelled?: boolean; host_changed?: boolean; models?: Choice['models']
}

async function call<T = Answer>($: Engine, args: string[], input = ''): Promise<T & { error?: string }> {
  let error = ''
  try {
    const r = await $.process.run(['python3', `${tools($)}/providers.py`, ...args], { timeoutMs: 600000, stdin: input })
    error = r.stderr
    return JSON.parse(r.stdout)
  } catch (e) {
    return { error: `python3 does not run: ${error.trim().split('\n').pop() || text(e)}` } as T & { error?: string }
  }
}

export async function loadModels($: Engine) {
  const r = await call<Partial<Info>>($, ['list'])
  await setInfo($, i => ({ ...i, providers: r.providers ?? i.providers, presets: r.presets ?? i.presets, error: r.error ?? '' }))
}

export const formOf = (id: string, p?: Provider): Form => ({
  id, label: p?.label ?? '', url: p?.url ?? 'https://', models: (p?.models ?? []).join(', '),
  context: String(p?.context ?? 200000), effort: (p?.effort ?? []).join(', '),
  ...(p?.details ? { details: p.details } : {}), ...(p?.hint ? { hint: p.hint } : {}),
  // A changed provider keeps the form of its key header. The connection test found it.
  ...(p?.default ? { default: p.default } : {}), ...(id ? {} : { auth: p?.auth }),
})

export async function saveForm($: Engine) {
  const form = (await getView($)).form
  if (!form) return
  const { hint: _hint, ...provider } = form
  const r = await call($, ['save'], JSON.stringify(provider))
  if (r.error) return void (await show($, { error: r.error }))
  await loadModels($)
  await setView($, v => {
    const { [r.id ?? '']: _old, ...tests } = v.tests
    return { ...v, form: null, error: r.host_changed ? 'The address has another host now. Enter the key again.' : '', tests }
  })
}

/** Runs 1 command for 1 provider and shows meanwhile that it runs. */
async function busy($: Engine, id: string, word: string, work: () => Promise<Answer>) {
  if ((await getView($)).busy[id]) return
  await setView($, v => ({ ...v, error: '', confirm: '', busy: { ...v.busy, [id]: word } }))
  let r: Answer = {}
  try {
    r = await work()
  } finally {
    await setView($, v => {
      const { [id]: _done, ...rest } = v.busy
      return { ...v, busy: rest, error: r.error ?? '' }
    })
  }
  await loadModels($)
}

export function enterKey($: Engine, id: string) {
  return busy($, id, 'The dialog for the key is open …', async () => {
    const r = await call($, ['key', id])
    if (r.ok) await setView($, v => ({ ...v, tests: Object.fromEntries(Object.entries(v.tests).filter(([k]) => k !== id)) }))
    return r
  })
}

export function testConnection($: Engine, id: string) {
  return busy($, id, 'The connection test runs …', async () => {
    const r = await call($, ['test', id])
    if (!r.error) await setView($, v => ({ ...v, tests: { ...v.tests, [id]: { ok: !!r.ok, text: r.text ?? '' } } }))
    return r
  })
}

/** “Add”: reads the list of the provider. The user chooses a model in it. */
export function listModels($: Engine, id: string) {
  return busy($, id, 'Reading the models of the provider …', async () => {
    const r = await call($, ['models', id])
    // An error stands at the provider, beside the button
    if (r.error) await setView($, v => ({ ...v, choice: null, tests: { ...v.tests, [id]: { ok: false, text: r.error! } } }))
    else await show($, { choice: { provider: id, models: r.models ?? [], search: '' } })
    return {}
  })
}

/** Tests the chosen model and adds it if the test is ok. The list stays open for more. */
export function addModel($: Engine, id: string, model: string, context: number) {
  return busy($, id, `The test of ${model} runs …`, async () => {
    const r = await call($, ['add', id, model, String(context || '')])
    if (!r.error) {
      await setView($, v => ({
        ...v, tests: { ...v.tests, [id]: { ok: !!r.ok, text: r.text ?? '' } },
        choice: v.choice && r.ok ? { ...v.choice, search: '', models: v.choice.models.filter(m => m.id !== model) } : v.choice,
      }))
    }
    return r
  })
}

export async function removeProvider($: Engine, id: string) {
  if ((await getView($)).confirm !== id) return void (await show($, { confirm: id }))
  await busy($, id, 'Removing …', () => call($, ['remove', id]))
}
