/** lock: the file cannot go to a worker. ask: off until the user switches it on. hint: only shown. */
export type Level = 'lock' | 'ask' | 'hint'
export type Finding = { line: number; kind: string; value: string; level: Level }
export type CheckedFile = {
  path: string; name: string; root: string | null; readable: boolean
  findings: Finding[]; counts: Record<Level, number>; digest: string
}
export type Recommendation = { provider?: string; model?: string; effort?: string; permissions?: string[]; reason?: string }
export type Card = {
  id: string; group: string; title: string; text: string; given: string; folder: string
  /** Files and folders as added. `proposed` are those of Claude: they stay off until the user takes them over. */
  files: string[]; proposed: string[]; approved: string[]; checked: CheckedFile[]; task: Finding[]; open: string[]
  switches: Record<string, boolean>
  provider: string; model: string; effort: string; recommendation: Recommendation | null; applied: boolean
  status: 'draft' | 'checking' | 'queued' | 'running' | 'done' | 'discarded'
  startedAt: number; lines: string[]; result: string; note: string
  /** Claude has the result. */
  delivered: boolean
}
export type Limits = { context: number; effort: string[]; default: string }
export type Provider = Limits & {
  label: string; url: string; auth: string; models: string[]; details?: Record<string, Limits>
  host?: string; key?: 'stored' | 'missing' | 'not needed'; hint?: string
}
export type Info = {
  web: string; webDetail: string; listEntries: number; listIgnored: number; listPath: string
  providers: Record<string, Provider>; presets: Record<string, Provider>; error: string
}
export type Form = {
  id: string; label: string; url: string; models: string; context: string; effort: string
  auth?: string; default?: string; details?: Record<string, Limits>; hint?: string
}
/** The open list of “Add”: the models of 1 provider that the user does not have. */
export type Choice = { provider: string; models: { id: string; context: number }[]; search: string }
export type View = {
  page: 'workers' | 'models'; all: boolean; form: Form | null; error: string; confirm: string
  busy: Record<string, string>; tests: Record<string, { ok: boolean; text: string }>; choice?: Choice | null
}

declare module 'claude-code' {
  interface PluginState {
    'seceff-worker': { cards: Shaped<Card[]>; info: Shaped<Info>; view: Shaped<View> }
  }
}
