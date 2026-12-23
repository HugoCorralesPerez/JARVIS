import { saveSettings } from '../lib/data'
import { attempt } from '../lib/store'
import type { Settings } from '../lib/types'
import { Draft } from '../ui'

export const save = <K extends keyof Settings>(section: K, change: Partial<Settings[K]>, done?: string) => attempt(saveSettings(section, change), done)

/** Un número con sus límites; se guarda al salir del campo. */
export function Num({ value, min, max, step, unit, label, onSave }: { value: number; min: number; max: number; step?: number; unit?: string; label: string; onSave: (v: number) => unknown }) {
  return (
    <span className="row num-field">
      <Draft
        className="s"
        type="number"
        aria-label={label}
        value={String(value)}
        min={min}
        max={max}
        step={step}
        onSave={(v) => v !== '' && onSave(Math.min(max, Math.max(min, Number(v))))}
      />
      {unit && <span className="small dim">{unit}</span>}
    </span>
  )
}
