import { ChartColumn, Table2 } from 'lucide-react'
import { type ReactNode, useLayoutEffect, useRef, useState } from 'react'
import { short } from '../lib/format'
import { IconButton, Panel } from '.'

export interface Series {
  key: string
  name: string
  color: string
}
export interface Row {
  label: string
  full?: string
  values: Record<string, number>
}

/** Divisiones «redondas» para un eje: 1, 2, 2,5 o 5 por una potencia de diez. */
export function ticks(max: number, wanted = 4): number[] {
  if (max <= 0) return [0, 1]
  // Todo lo que se dibuja son recuentos: por debajo de 1 no hay división que valga.
  const raw = Math.max(1, max / wanted)
  const power = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw)!
  const count = Math.ceil(max / step - 1e-9)
  return Array.from({ length: count + 1 }, (_, i) => +(i * step).toPrecision(12))
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry!.contentRect.width)))
    observer.observe(ref.current!)
    return () => observer.disconnect()
  }, [])
  return [ref, width] as const
}

/** Barra con el extremo del dato redondeado y la base recta. */
const bar = (x: number, y: number, w: number, h: number, r: number) => {
  const k = Math.min(r, h, w / 2)
  return `M${x},${y + h}V${y + k}Q${x},${y} ${x + k},${y}H${x + w - k}Q${x + w},${y} ${x + w},${y + k}V${y + h}Z`
}

export function Columns({ rows, series, unit = '', height = 190, label }: { rows: Row[]; series: Series[]; unit?: string; height?: number; label: string }) {
  const [ref, width] = useWidth()
  const [hover, setHover] = useState<number | null>(null)
  const totals = rows.map((r) => series.reduce((sum, s) => sum + (r.values[s.key] ?? 0), 0))
  const scale = ticks(Math.max(...totals, 0))
  const top = scale.at(-1)!
  const left = Math.max(...scale.map((t) => short(t).length)) * 7 + 10
  const base = height - 24
  const y = (v: number) => base - (v / top) * (base - 10)
  const slot = (width - left) / Math.max(rows.length, 1)
  const thick = Math.min(24, Math.max(3, slot * 0.62))
  const every = Math.max(1, Math.ceil(rows.length / Math.max(2, Math.floor((width - left) / 62))))
  const active = hover === null ? null : rows[hover]
  return (
    <div ref={ref} className="chart" onPointerLeave={() => setHover(null)}>
      {width > 0 && (
        <svg height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label}>
          {scale.map((t) => (
            <g key={t}>
              <line className="grid" x1={left} x2={width} y1={y(t)} y2={y(t)} />
              <text x={left - 8} y={y(t) + 4} textAnchor="end">
                {short(t)}
              </text>
            </g>
          ))}
          {rows.map((row, i) => {
            let from = 0
            const x = left + slot * i + (slot - thick) / 2
            const visible = series.filter((s) => (row.values[s.key] ?? 0) > 0)
            return (
              <g key={i} opacity={hover === null || hover === i ? 1 : 0.5}>
                {visible.map((s, n) => {
                  const value = row.values[s.key]!
                  const gap = n < visible.length - 1 ? 2 : 0
                  const h = Math.max(1.5, y(from) - y(from + value) - gap)
                  const bottom = y(from)
                  from += value
                  const last = n === visible.length - 1
                  return <path key={s.key} fill={s.color} d={bar(x, bottom - h, thick, h, last ? 4 : 0)} />
                })}
                {i % every === 0 && (
                  <text x={x + thick / 2} y={height - 6} textAnchor="middle">
                    {row.label}
                  </text>
                )}
                <rect
                  className="hit"
                  x={left + slot * i}
                  y={0}
                  width={slot}
                  height={base}
                  tabIndex={totals[i] ? 0 : -1}
                  onPointerEnter={() => setHover(i)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(null)}
                  aria-label={`${row.full ?? row.label}: ${short(totals[i]!)} ${unit}`}
                />
              </g>
            )
          })}
        </svg>
      )}
      {active && (
        <Tip x={left + slot * (hover! + 0.5)} width={width}>
          <span>{active.full ?? active.label}</span>
          {series.map((s) => (
            <span key={s.key}>
              <i style={{ background: s.color }} />
              <b>{short(active.values[s.key] ?? 0)}</b> {s.name.toLowerCase()}
            </span>
          ))}
        </Tip>
      )}
    </div>
  )
}

function Tip({ x, width, children }: { x: number; width: number; children: ReactNode }) {
  const right = x > width / 2
  return (
    <div className="tip" style={{ top: 4, ...(right ? { right: width - x + 14 } : { left: x + 14 }) }}>
      {children}
    </div>
  )
}

export function Legend({ series }: { series: Series[] }) {
  return (
    <div className="legend">
      {series.map((s) => (
        <span key={s.key}>
          <i style={{ background: s.color }} />
          {s.name}
        </span>
      ))}
    </div>
  )
}

/** Un gráfico siempre tiene al lado su tabla: los mismos datos sin depender de la vista ni del ratón. */
export function ChartPanel({ title, rows, series, unit, first, children, note }: { title: string; rows: Row[]; series: Series[]; unit?: string; first: string; children: ReactNode; note?: ReactNode }) {
  const [table, setTable] = useState(false)
  return (
    <Panel
      title={title}
      extra={<IconButton size="s" icon={table ? ChartColumn : Table2} label={table ? 'Ver gráfico' : 'Ver tabla'} aria-pressed={table} onClick={() => setTable(!table)} />}
    >
      {table ? (
        <div className="scroll-x" style={{ maxHeight: 260, overflowY: 'auto' }}>
          <table className="table">
            <thead>
              <tr>
                <th>{first}</th>
                {series.map((s) => (
                  <th key={s.key} className="right">
                    {s.name}
                    {unit ? ` (${unit})` : ''}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows
                .filter((r) => series.some((s) => r.values[s.key]))
                .map((r) => (
                  <tr key={r.label + r.full}>
                    <td>{r.full ?? r.label}</td>
                    {series.map((s) => (
                      <td key={s.key} className="right">
                        {short(r.values[s.key] ?? 0)}
                      </td>
                    ))}
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="stack">
          {series.length > 1 && <Legend series={series} />}
          {children}
        </div>
      )}
      {note && (
        <p className="small dim" style={{ marginTop: 12 }}>
          {note}
        </p>
      )}
    </Panel>
  )
}

/** Barras horizontales con el valor en la punta: para comparar pocas categorías con nombre largo. */
export function Bars({ rows, unit = '' }: { rows: { label: string; value: number; hint?: string }[]; unit?: string }) {
  const top = Math.max(...rows.map((r) => r.value), 1)
  return (
    <ul className="stack" style={{ gap: 11 }}>
      {rows.map((r) => (
        <li key={r.label} title={r.hint}>
          <div className="row small" style={{ marginBottom: 5 }}>
            <span className="grow clip">{r.label}</span>
            <b className="num" style={{ fontWeight: 620 }}>
              {short(r.value)} {unit}
            </b>
          </div>
          <div style={{ height: 8, width: `${Math.max(1.5, (r.value / top) * 100)}%`, background: 'var(--s1)', borderRadius: '0 4px 4px 0' }} />
        </li>
      ))}
    </ul>
  )
}
