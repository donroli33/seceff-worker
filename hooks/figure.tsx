import type { ClientSurface } from 'claude-code'

/** The sentry at the foot of the pane: it walks while a worker runs. If none runs, it goes back to the left and stands. */
type Place = { x: number; way: 1 | -1; step: number }

// 1 letter is 1 square: B body, K eye, S shield, Y bolt. 2 lines of letters are 1 row of the terminal.
const COLORS: Record<string, string> = { B: '#5fafd7', K: '#121212', S: '#dadada', Y: '#ffd75f' }
const BODY = [
  '..BBBBBBB....',
  '..BBBBBBB....',
  '..BKBBBKB....',
  'BBBBBBBBSSSYS',
  'BBBBBBBBSSYSS',
  '..BBBBBBSYYYS',
  '..BBBBBB.SYS.',
]
const LEGS = ['..B.B.B...S..', '...BB.B...S..'] // the 2 steps of the walk
const WIDTH = BODY[0]!.length
const PACE = 160 // milliseconds for each column
const HOME: Place = { x: 0, way: 1, step: 0 }

type Cell = { sign: string; color?: string; backgroundColor?: string }
const cell = (top: string, low: string): Cell => {
  if (top === '.' && low === '.') return { sign: ' ' }
  if (top === low) return { sign: '█', color: COLORS[top] }
  if (low === '.') return { sign: '▀', color: COLORS[top] }
  if (top === '.') return { sign: '▄', color: COLORS[low] }
  return { sign: '▀', color: COLORS[top], backgroundColor: COLORS[low] }
}
/** The rows of 1 picture, each as runs of cells with the same colors. */
const rows = (legs: string, way: 1 | -1) => {
  const lines = [...BODY, legs].map(l => (way === 1 ? l : [...l].reverse().join('')))
  return [0, 2, 4, 6].map(y => [...lines[y]!].reduce<Cell[]>((runs, top, x) => {
    const next = cell(top, lines[y + 1]![x]!)
    const last = runs[runs.length - 1]
    if (last && last.color === next.color && last.backgroundColor === next.backgroundColor) last.sign += next.sign
    else runs.push(next)
    return runs
  }, []))
}

// The timer outlives the call that starts it, so it reads the newest value here.
let working = false
let timer: (() => void) | null = null

export default function Figure(props: { working: boolean }, surface: ClientSurface<Place>) {
  const { Box, Text } = surface.elements
  working = props.working && !(surface as { isMotionReduced?: boolean }).isMotionReduced
  if (!surface.state) timer = null // the pane was closed and opened again
  const { x, way, step } = surface.state ?? HOME

  const move = () => {
    const at = surface.state ?? HOME
    if (!working && at.x === 0) {
      timer?.()
      timer = null
      return surface.setState(HOME)
    }
    const end = Math.max(0, surface.columns - WIDTH)
    const next = !working || at.x >= end ? -1 : at.x <= 0 ? 1 : at.way
    surface.setState({ x: Math.min(end, Math.max(0, at.x + next)), way: next, step: at.step + 1 })
  }
  if (working && !timer) {
    timer = surface.every(PACE, move)
    surface.setState(surface.state ?? HOME)
  }

  return (
    <Box flexDirection="column" paddingLeft={x}>
      {rows(LEGS[step % 2]!, way).map((runs, y) => (
        <Text key={`y-${y}`}>{runs.map((r, n) => <Text key={`r-${n}`} color={r.color} backgroundColor={r.backgroundColor}>{r.sign}</Text>)}</Text>
      ))}
    </Box>
  )
}
