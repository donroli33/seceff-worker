import { atom, read, update } from 'claude-code'
import type { EngineInterface as Engine } from 'claude-code'

import type { Card, CheckedFile, Info, Limits, View } from '../types'

export const PANE = 'seceff-worker'
export const TITLE = 'SecEff Worker'
export const SWITCHES = ['scripts', 'packages', 'web', 'browser'] as const

const cards = atom({ plugin: 'seceff-worker', key: 'cards' } as const, [] as Card[], { shape: 'c-1' })
const info = atom(
  { plugin: 'seceff-worker', key: 'info' } as const,
  { web: '', webDetail: '', listEntries: 0, listIgnored: 0, listPath: '', providers: {}, presets: {}, error: '' } as Info,
  { shape: 'i-1' },
)
const view = atom(
  { plugin: 'seceff-worker', key: 'view' } as const,
  { page: 'workers', all: false, form: null, error: '', confirm: '', busy: {}, tests: {} } as View,
  { shape: 'v-1' },
)

/** Values of 1 load of the module. A reload starts them again. */
export const session = { base: '.', options: {} as Record<string, unknown> }

export const setting = (name: string, standard: number) => {
  const n = Math.floor(Number(session.options[name]))
  return n >= 1 ? n : standard
}
// The engine follows $ into another file only through a function declaration, and it reads a state only in the file of its atom.
export function getCards($: Engine) {
  return read($, cards)
}
export function getInfo($: Engine) {
  return read($, info)
}
export function getView($: Engine) {
  return read($, view)
}
export function setCards($: Engine, fn: (l: Card[]) => Card[]) {
  return update($, cards, fn)
}
export function setInfo($: Engine, fn: (i: Info) => Info) {
  return update($, info, fn)
}
export function setView($: Engine, fn: (v: View) => View) {
  return update($, view, fn)
}
export function tools($: Engine) {
  return `${$.plugin.root}/tools`
}
export const text = (e: unknown) => String(e instanceof Error ? e.message : e).slice(0, 200)
export function change($: Engine, id: string, fn: (c: Card) => Card) {
  return update($, cards, l => l.map(c => (c.id === id ? fn(c) : c)))
}
export async function find($: Engine, id: string) {
  return (await read($, cards)).find(c => c.id === id)
}
export function show($: Engine, part: Partial<View>) {
  return update($, view, v => ({ ...v, ...part }))
}
export const active = (c: Card) => c.status === 'checking' || c.status === 'queued' || c.status === 'running'

/** Limits of 1 model of the user. */
export const limits = (i: Info, provider: string, model: string): Limits =>
  i.providers[provider]?.details?.[model] ?? i.providers[provider] ?? { context: 200000, effort: [], default: 'high' }

export const isLocked = (f: CheckedFile) => f.counts.lock > 0
export const isClean = (f: CheckedFile) => f.readable && !f.counts.lock && !f.counts.ask
/** The entry of the card that brought this file: the file itself or its folder. */
export const entryOf = (f: CheckedFile) => f.root ?? f.path
