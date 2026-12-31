import type { EngineInterface as Engine } from 'claude-code'

import type { Card, CheckedFile, Choice, Form, Info, Provider, View } from '../types'
import { active, change, entryOf, getCards, getInfo, getView, isClean, isLocked, limits, setting, setView, show, SWITCHES } from './state'
import { addModel, enterKey, formOf, listModels, removeProvider, saveForm, testConnection } from './models'
import { addFiles, applyRecommendation, check, discard, endOf, installWeb, obstacle, removeEntry, reopen, resolve, start, stop } from './runs'

const LABELS: Record<string, string> = {
  scripts: 'Run scripts (Bash)', packages: 'Install packages (pip, uv)', web: 'Read the web (WebFetch, WebSearch)',
  browser: 'Browser (JavaScript and stealth)',
}
const FINDINGS = 5 // lines for each file
const FILES = 200 // rows for each open folder
const MODELS = 20 // models in the list of “Add”, the search shows the others
const DONE = 6 // finished runs without “Show all”
const LOW = 16 // a pane with fewer rows shows no figure

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`
const summary = (f: CheckedFile) => [
  f.counts.lock ? `${f.counts.lock} locked` : '', f.counts.ask ? `${f.counts.ask} to check` : '', f.counts.hint ? plural(f.counts.hint, 'hint') : '',
].filter(Boolean).join(', ') || 'no findings'

export async function drawPane($: Engine, e: any) {
  const { Box, Text, Button, Input, Select, Client } = $.ui.resolve(e) as any
  const list = (await getCards($)).filter(c => c.status !== 'discarded')
  const i = await getInfo($)
  const v = await getView($)

  const row = (k: string, ...children: any[]) => <Box key={k} flexDirection="row" gap={1} flexWrap="wrap">{children}</Box>
  const button = (k: string, label: string, onPress: () => unknown, variant?: 'primary') => {
    const press = async () => {
      if (v.confirm && !label.endsWith('sure?')) await show($, { confirm: '' }) // another click takes the question back
      await onPress()
    }
    return <Button key={k} variant={variant ?? 'secondary'} onPress={() => void press()}>{label}</Button>
  }
  const toggle = (k: string, on: boolean, text: string, onPress: () => unknown, ...more: any[]) =>
    row(`r-${k}`, button(k, on ? '● On ' : '○ Off', onPress, on ? 'primary' : undefined), <Text>{text}</Text>, ...more)

  // --- models ---

  const field = (form: Form, k: 'label' | 'url' | 'models' | 'context' | 'effort', label: string, placeholder: string) => {
    const put = (value: string) => setView($, x => ({ ...x, form: x.form ? { ...x.form, [k]: value } : null }))
    return <Input key={`form-${k}`} label={label} placeholder={placeholder} value={form[k]} onInput={(t: string) => void put(t)} onSubmit={(t: string) => void put(t)} />
  }
  const formView = (form: Form) => (
    <Box key="form" flexDirection="column" gap={1} borderStyle="round" paddingX={1}>
      <Text bold>{form.id ? 'Change model provider' : 'Add model provider'}</Text>
      {form.hint ? <Text dimColor>{form.hint}</Text> : null}
      {field(form, 'label', 'Name', 'My provider')}
      {field(form, 'url', 'Address', 'https://api.example.com/anthropic')}
      <Text dimColor>The address of the Anthropic interface (Messages API), without /v1/messages.</Text>
      {field(form, 'models', 'Models', 'model-1, model-2')}
      {field(form, 'context', 'Context in tokens', '200000')}
      {field(form, 'effort', 'Effort levels', 'low, medium, high, max, or empty')}
      {v.error ? <Text color="error">{v.error}</Text> : null}
      {row('form-b', button('form-save', 'Save', () => saveForm($), 'primary'), button('form-cancel', 'Cancel', () => show($, { form: null, error: '' })))}
    </Box>
  )
  const choose = (id: string, list: Choice) => {
    const words = list.search.toLowerCase()
    const fits = list.models.filter(m => m.id.toLowerCase().includes(words))
    const search = (t: string) => setView($, x => ({ ...x, choice: x.choice ? { ...x.choice, search: t.trim() } : null }))
    return (
      <Box flexDirection="column" marginTop={1}>
        <Text bold>Choose a model to add</Text>
        {list.models.length ? <Text dimColor>The model gets a test first, with up to 3 small paid requests. It is added if it works.</Text> : <Text>You have all models of this provider.</Text>}
        {list.models.length > MODELS ? <Input key={`search-${id}`} label="Search" placeholder="part of the name" value={list.search} onInput={(t: string) => void search(t)} onSubmit={(t: string) => void search(t)} /> : null}
        {fits.slice(0, MODELS).map(m => row(`pick-r-${id}-${m.id}`, button(`pick-${id}-${m.id}`, m.id, () => addModel($, id, m.id, m.context)),
          m.context ? <Text dimColor>context {String(m.context)}</Text> : null))}
        {fits.length > MODELS ? <Text dimColor>{String(fits.length - MODELS)} more. Use the search.</Text> : null}
        {list.models.length && !fits.length ? <Text>No model with this name.</Text> : null}
        {row(`pick-close-${id}`, button(`close-${id}`, 'Close list', () => show($, { choice: null })))}
      </Box>
    )
  }
  const provider = (id: string, p: Provider) => {
    const test = v.tests[id]
    return (
      <Box key={`pr-${id}`} flexDirection="column" borderStyle="round" paddingX={1}>
        <Text bold>{p.label}</Text>
        <Text>{p.models.join(', ')}</Text>
        <Text dimColor>Sends to {p.host} · context {String(p.context)} · effort {p.effort.join(', ') || 'fixed'} · key {p.key}</Text>
        {test ? <Text color={test.ok ? 'success' : 'error'}>{test.ok ? '✓' : '✗'} {test.text}</Text> : null}
        {v.busy[id] ? <Text dimColor>{v.busy[id]}</Text> : row(
          `pr-b-${id}`,
          button(`key-${id}`, p.key === 'stored' ? 'Replace key' : 'Enter key', () => enterKey($, id), p.key === 'missing' ? 'primary' : undefined),
          button(`test-${id}`, 'Test connection', () => testConnection($, id)),
          button(`add-model-${id}`, 'Add', () => listModels($, id)),
          button(`edit-${id}`, 'Change', () => show($, { form: formOf(id, p), error: '', confirm: '' })),
          button(`del-${id}`, v.confirm === id ? 'Remove with key: sure?' : 'Remove', () => removeProvider($, id)),
        )}
        {v.choice?.provider === id && !v.busy[id] ? choose(id, v.choice) : null}
      </Box>
    )
  }
  const models = () => (
    <Box flexDirection="column" gap={1}>
      {i.error ? <Text color="error">{i.error}</Text> : null}
      {v.form ? formView(v.form) : null}
      {!v.form && v.error ? <Text color="error">{v.error}</Text> : null}
      {Object.entries(i.providers).map(([id, p]) => provider(id, p))}
      {Object.keys(i.providers).length ? <Text dimColor>“Test connection” sends up to 3 small paid requests. “Add” shows more models of the provider.</Text> : v.form ? null : <Text>No model yet. Choose a provider:</Text>}
      {v.form ? null : (
        <Box flexDirection="column">
          <Text bold>Add a provider</Text>
          {row('presets',
            ...Object.entries(i.presets).map(([id, p]) => button(`add-${id}`, p.label, () => show($, { form: formOf('', p), error: '', confirm: '' }))),
            button('add-custom', 'Custom', () => show($, { form: formOf(''), error: '', confirm: '' })))}
        </Box>
      )}
    </Box>
  )

  // --- draft ---

  const findings = (c: Card, k: string, list: CheckedFile['findings'], total: number) => (
    <Box key={`fi-${c.id}-${k}`} flexDirection="column">
      {list.slice(0, FINDINGS).map((f, n) => (
        <Text key={`fu-${c.id}-${k}-${n}`} dimColor>{'  '}{f.line ? `Line ${f.line}, ` : ''}{f.kind}: {f.value}</Text>
      ))}
      {total > FINDINGS ? <Text dimColor>{'  '}and {String(total - FINDINGS)} more</Text> : null}
    </Box>
  )
  const bare = (c: Card) => c.checked.length > 0 && !c.approved.length
  /** A paid run without its files is mostly a mistake, so it needs a second click. */
  const go = async (c: Card) => {
    if (bare(c) && !obstacle(c, i) && v.confirm !== `go-${c.id}`) return void (await show($, { confirm: `go-${c.id}` }))
    await show($, { confirm: '' })
    await start($, c.id)
  }
  const total = (f: CheckedFile) => f.counts.lock + f.counts.ask + f.counts.hint
  const flip = (c: Card, paths: string[], on: boolean) => change($, c.id, x => ({
    ...x, approved: on ? [...new Set([...x.approved, ...paths])] : x.approved.filter(p => !paths.includes(p)),
  }))
  const file = (c: Card, f: CheckedFile, ...more: any[]) => (
    <Box key={`d-${c.id}-${f.path}`} flexDirection="column">
      {isLocked(f)
        ? row(`r-f-${c.id}-${f.path}`, <Text bold>■ Locked</Text>, <Text>{f.name} ({summary(f)})</Text>, ...more)
        : toggle(`f-${c.id}-${f.path}`, c.approved.includes(f.path), `${f.name} (${summary(f)})`, () => flip(c, [f.path], !c.approved.includes(f.path)), ...more)}
      {findings(c, f.path, f.findings, total(f))}
    </Box>
  )
  const entry = (c: Card, path: string) => {
    const mine = c.checked.filter(f => entryOf(f) === path)
    const remove = button(`rm-${c.id}-${path}`, 'Remove', () => removeEntry($, c.id, path))
    const single = mine.find(f => f.root === null)
    if (single) return file(c, single, remove)
    const name = `${path.split('/').pop()}/`
    if (!mine.length) return row(`e-${c.id}-${path}`, <Text>{name} (nothing to send)</Text>, remove)
    const clean = mine.filter(isClean).map(f => f.path)
    const on = mine.filter(f => c.approved.includes(f.path)).length
    const allOn = clean.length > 0 && clean.every(p => c.approved.includes(p))
    const isOpen = c.open.includes(path)
    const special = mine.filter(f => !isClean(f))
    const rows = (isOpen ? [...special, ...mine.filter(isClean)] : special).slice(0, isOpen ? FILES : 20)
    return (
      <Box key={`e-${c.id}-${path}`} flexDirection="column">
        {toggle(`fo-${c.id}-${path}`, allOn, `${name} ${plural(mine.length, 'file')}, ${on} on, ${special.length} with findings`,
          () => flip(c, allOn ? mine.map(f => f.path) : clean, !allOn),
          button(`op-${c.id}-${path}`, isOpen ? 'Hide files' : 'Show files', () => change($, c.id, x => ({ ...x, open: isOpen ? x.open.filter(p => p !== path) : [...x.open, path] }))),
          remove)}
        <Box flexDirection="column" paddingLeft={2}>
          {rows.map(f => file(c, f))}
          {(isOpen ? mine : special).length > rows.length ? <Text dimColor>and {String((isOpen ? mine : special).length - rows.length)} more files</Text> : null}
        </Box>
      </Box>
    )
  }
  const recommendation = (c: Card) => {
    const r = c.recommendation
    if (!r) return null
    const m = resolve(i, r)
    const model = m ? `${i.providers[m.provider]?.label}, ${m.model}` : r.provider || r.model ? `${[r.provider, r.model].filter(Boolean).join(', ')} (not in your models)` : ''
    const permissions = SWITCHES.filter(s => r.permissions?.includes(s)).map(s => LABELS[s])
    return (
      <Box key={`re-${c.id}`} flexDirection="column">
        <Text bold>Recommendation of Claude</Text>
        <Text>{[model, r.effort ? `effort ${r.effort}` : '', `permissions: ${permissions.join(', ') || 'none'}`].filter(Boolean).join(' · ')}</Text>
        {r.reason ? <Text dimColor>{r.reason}</Text> : null}
        {c.applied ? <Text dimColor>Taken over. You can still change everything.</Text>
          : row(`re-b-${c.id}`, button(`apply-${c.id}`, 'Apply recommendation', () => applyRecommendation($, c.id)))}
      </Box>
    )
  }
  const browserSetup = (c: Card) => {
    if (!c.switches.browser || i.web === 'ready') return null
    if (i.web === 'installing') return <Text dimColor>The browser installation runs. This can take some minutes.</Text>
    return (
      <Box key={`web-${c.id}`} flexDirection="column">
        <Text>{i.web === 'failed' ? `Browser installation failed. ${i.webDetail}` : 'The browser is not installed yet.'}</Text>
        {row(`web-r-${c.id}`, button(`web-b-${c.id}`, 'Install browser', () => installWeb($)))}
      </Box>
    )
  }
  const model = (c: Card) => {
    const ids = Object.keys(i.providers)
    if (!ids.length) return row(`no-${c.id}`, <Text>No model yet.</Text>, button(`no-b-${c.id}`, 'Add a model', () => show($, { page: 'models' }), 'primary'))
    const p = i.providers[c.provider]
    const levels = limits(i, c.provider, c.model).effort
    const choose = (id: string, m: string) => change($, c.id, x => ({ ...x, provider: id, model: m, effort: limits(i, id, m).default, note: '' }))
    return (
      <Box flexDirection="column">
        <Select key={`p-${c.id}-${c.provider}`} label="Provider" value={c.provider}
          options={[...(p ? [] : [{ value: c.provider, label: 'Choose …' }]), ...ids.map(n => ({ value: n, label: i.providers[n]!.label }))]}
          onSelect={(id: string) => void (i.providers[id] ? choose(id, i.providers[id]!.models[0] ?? '') : undefined)} />
        {p ? <Select key={`m-${c.id}-${c.provider}-${c.model}`} label="Model" value={c.model}
          options={[...(p.models.includes(c.model) ? [] : [{ value: c.model, label: 'Choose …' }]), ...p.models.map(m => ({ value: m, label: m }))]}
          onSelect={(m: string) => void (p.models.includes(m) ? choose(c.provider, m) : undefined)} /> : null}
        {p && levels.length ? <Select key={`e-${c.id}-${c.model}-${c.effort}`} label="Effort" value={c.effort}
          options={levels.map(f => ({ value: f, label: f }))}
          onSelect={(f: string) => void change($, c.id, x => ({ ...x, effort: f }))} /> : null}
        {p ? <Text dimColor>The task and the files that are on go to {p.host}.</Text> : null}
        {p?.key === 'missing' ? row(`k-${c.id}`, <Text>The API key is missing.</Text>, button(`k-b-${c.id}`, 'Enter key', () => enterKey($, c.provider), 'primary')) : null}
      </Box>
    )
  }
  const draft = (c: Card) => (
    <Box flexDirection="column" gap={1}>
      <Text bold>{c.title}</Text>
      <Box flexDirection="column">
        <Text dimColor>Task. You can change the text before the start.</Text>
        <Input key={`t-${c.id}`} rows={8} value={c.text} submitLabel="check"
          onInput={(t: string) => void change($, c.id, x => ({ ...x, text: t }))}
          onSubmit={(t: string) => void change($, c.id, x => ({ ...x, text: t })).then(() => check($, c.id))} />
        {c.task.length ? <Text>Findings in the task text:</Text> : null}
        {findings(c, 'task', c.task, c.task.length)}
      </Box>
      {recommendation(c)}
      <Box flexDirection="column">
        <Text bold>Files</Text>
        {c.files.length ? c.files.filter(f => c.status !== 'checking' || c.checked.some(d => entryOf(d) === f)).map(f => entry(c, f)) : <Text dimColor>No files.</Text>}
        <Text dimColor>{i.listEntries
          ? `Personal list: ${plural(i.listEntries, 'entry').replace('entrys', 'entries')}${i.listIgnored ? `, ${i.listIgnored} ignored (below 4 characters)` : ''}`
          : `No personal list, so names are only hints. Optional file: ${i.listPath}`}</Text>
        {row(`fb-${c.id}`, button(`add-${c.id}`, 'Add files', () => addFiles($, c.id, false)), button(`addf-${c.id}`, 'Add folder', () => addFiles($, c.id, true)),
          button(`ch-${c.id}`, 'Check again', () => check($, c.id)))}
      </Box>
      <Box flexDirection="column">
        <Text bold>Permissions</Text>
        {SWITCHES.map(s => toggle(`s-${c.id}-${s}`, !!c.switches[s], LABELS[s] ?? s,
          () => change($, c.id, x => ({ ...x, switches: { ...x.switches, [s]: !x.switches[s] } }))))}
        {c.switches.web || c.switches.browser ? <Text dimColor>With web or browser on, the guard does not stop new email addresses, IBANs and card numbers.</Text> : null}
        {browserSetup(c)}
      </Box>
      <Box flexDirection="column">
        <Text bold>Model</Text>
        {model(c)}
      </Box>
      {c.note ? <Text color="warning">{c.note}</Text> : null}
      {bare(c) ? <Text color="warning">All files are off. The worker gets none of them. Switch them on, or press “Apply recommendation”.</Text> : null}
      {row(`go-r-${c.id}`, button(`go-${c.id}`, c.status === 'checking' ? 'Check runs …' : bare(c) ? `Start without files${v.confirm === `go-${c.id}` ? ': sure?' : ''}` : 'Start worker', () => go(c), obstacle(c, i) || bare(c) ? undefined : 'primary'),
        button(`dis-${c.id}`, v.confirm === c.id ? 'Discard: sure?' : 'Discard', () => discard($, c.id)))}
    </Box>
  )

  // --- run ---

  const run = (c: Card) => {
    const end = c.status === 'done' ? endOf(c.result) : undefined
    const word = end ? `${end.status === 'ok' ? '✓' : '✗'} ${end.status}` : c.status === 'queued' ? 'waits for a free place' : 'running'
    return (
      <Box flexDirection="column">
        <Text bold>{c.title} · {word}</Text>
        {end?.reason ? <Text color={end.status === 'ok' ? undefined : 'error'}>{end.reason}</Text> : null}
        {end?.files_new?.length ? <Text>Results: {end.results}</Text> : null}
        <Text dimColor>{i.providers[c.provider]?.label ?? c.provider} · {c.model} · effort {c.effort} · folder {c.folder}</Text>
        {c.lines.slice(end ? -6 : -12).map((z, n) => <Text key={`z-${c.id}-${n}`} dimColor={!!end}>{z.length > 200 ? `${z.slice(0, 200)} …` : z}</Text>)}
        {c.note ? <Text>{c.note}</Text> : null}
        {row(`run-b-${c.id}`, ...(end
          ? [button(`new-${c.id}`, 'Open as a new draft', () => reopen($, c.id)), button(`dis-${c.id}`, 'Remove from list', () => discard($, c.id))]
          : [button(`stop-${c.id}`, c.status === 'queued' ? 'Back to draft' : 'Stop', () => stop($, c.id))]))}
      </Box>
    )
  }

  const done = list.filter(c => c.status === 'done')
  const hidden = v.all ? 0 : Math.max(0, done.length - DONE)
  const old = new Set(done.slice(0, hidden).map(c => c.id))
  // The newest group first, inside a group in the order of Claude
  const shown = list.filter(c => !old.has(c.id)).sort((a, b) => (a.group === b.group ? 0 : a.group < b.group ? 1 : -1))
  const running = list.filter(c => c.status === 'running').length
  const queued = list.filter(c => c.status === 'queued').length
  const page = (
    <Box flexDirection="column" gap={1} overflowY="scroll">
      {row('top',
        button('page-workers', 'Workers', () => show($, { page: 'workers' }), v.page === 'workers' ? 'primary' : undefined),
        button('page-models', 'Models', () => show($, { page: 'models' }), v.page === 'models' ? 'primary' : undefined),
        <Text dimColor>{`${running} of ${setting('max_runs', 3)} places in use${queued ? `, ${queued} waiting` : ''}`}</Text>)}
      {v.page === 'models' ? models() : (
        <Box flexDirection="column" gap={1}>
          {list.length ? null : <Text dimColor>No draft yet. Ask Claude: “Give this task to a SecEff Worker: …”</Text>}
          {!list.length && !Object.keys(i.providers).length ? row('first', <Text>First step:</Text>, button('first-b', 'Add a model', () => show($, { page: 'models' }), 'primary')) : null}
          {shown.map(c => (
            <Box key={`c-${c.id}`} flexDirection="column" gap={1} borderStyle="round" paddingX={1}>
              {c.status === 'draft' || c.status === 'checking' ? draft(c) : run(c)}
            </Box>
          ))}
          {hidden || v.all ? row('older', button('older-b', v.all ? 'Show fewer finished runs' : `Show ${hidden} older finished runs`, () => show($, { all: !v.all }))) : null}
        </Box>
      )}
    </Box>
  )
  // Not every surface has “Client”, for example the mobile app
  const figure = Client && e.props.scroll.bodyRows >= LOW
    ? <Box mono flexShrink={0} height={4}><Client key="figure" module="./figure.tsx" props={{ working: running > 0 }} width="100%" height={4} /></Box> : null
  return <Box flexDirection="column">{page}{figure}</Box>
}
