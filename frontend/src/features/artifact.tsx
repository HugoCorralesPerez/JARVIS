import { BookPlus, ChartColumn, Code, Download, File, FileText, FolderOpen, type LucideIcon, Table2 } from 'lucide-react'
import { useState } from 'react'
import { api } from '../lib/api'
import { refresh, useApi } from '../lib/data'
import { bytes, dateTime } from '../lib/format'
import { attempt } from '../lib/store'
import type { Artifact } from '../lib/types'
import { Button, Layer, Load } from '../ui'
import { CodeBlock, Markdown } from '../ui/markdown'
import { useAgentNames } from './chat'

const ICONS: Record<Artifact['kind'], LucideIcon> = { documento: FileText, código: Code, datos: Table2, gráfico: ChartColumn, archivo: File }

export function ArtifactLine({ artifact: a }: { artifact: Artifact }) {
  const [open, setOpen] = useState(false)
  const Icon = ICONS[a.kind] ?? File
  return (
    <>
      <button type="button" className="line" onClick={() => setOpen(true)}>
        <Icon size={19} style={{ color: 'var(--cold)' }} />
        <span className="grow">
          <span className="clip" style={{ display: 'block', fontWeight: 560 }}>
            {a.title}
          </span>
          <span className="small dim clip" style={{ display: 'block' }}>
            {a.path.split('/').at(-1)}
          </span>
        </span>
        <span className="small dim">{bytes(a.size)}</span>
      </button>
      {open && <Viewer id={a.id} onClose={() => setOpen(false)} />}
    </>
  )
}

/** Tabla sencilla para los CSV: suficiente para comprobar un resultado sin salir de aquí. */
export function parseCsv(text: string, limit = 200): string[][] {
  const separator = (text.split('\n', 1)[0]!.match(/;/g)?.length ?? 0) > (text.split('\n', 1)[0]!.match(/,/g)?.length ?? 0) ? ';' : ','
  const rows: string[][] = [[]]
  let cell = ''
  let quoted = false
  for (let i = 0; i < text.length && rows.length <= limit + 1; i++) {
    const c = text[i]!
    if (quoted) {
      if (c !== '"') cell += c
      else if (text[i + 1] === '"') cell += text[++i]
      else quoted = false
    } else if (c === '"') quoted = true
    else if (c === separator) rows.at(-1)!.push(cell), (cell = '')
    else if (c === '\n') rows.at(-1)!.push(cell.replace(/\r$/, '')), (cell = ''), rows.push([])
    else cell += c
  }
  if (cell || rows.at(-1)!.length) rows.at(-1)!.push(cell)
  return rows.filter((r) => r.length > 1 || r[0]).slice(0, limit + 1)
}

export function Viewer({ id, onClose }: { id: string; onClose: () => void }) {
  const artifact = useApi<Artifact>(`/artifacts/${id}`)
  const names = useAgentNames()
  const a = artifact.data
  const file = `/api/artifacts/${id}/file`
  const extension = a?.path.split('.').at(-1)?.toLowerCase() ?? ''
  return (
    <Layer
      kind="drawer"
      width={900}
      title={a?.title ?? 'Resultado'}
      onClose={onClose}
      foot={
        <>
          <Button icon={BookPlus} variant="ghost" onClick={() => attempt(api.post(`/artifacts/${id}/knowledge`).then(() => refresh('/documents')), 'Añadido a Knowledge')}>
            Añadir a Knowledge
          </Button>
          <Button icon={FolderOpen} onClick={() => attempt(api.post(`/artifacts/${id}/reveal`))}>
            Mostrar en Finder
          </Button>
          <a className="btn primary" href={`${file}?download=true`} download>
            <Download /> Descargar
          </a>
        </>
      }
    >
      <Load of={artifact} height={200}>
        {(a) => (
          <div className="stack">
            <p className="small dim">
              {names[a.agent_id] ?? 'JARVIS'}, {dateTime(a.updated_at)}, {bytes(a.size)}
            </p>
            {a.kind === 'gráfico' ? (
              <img src={file} alt={a.title} style={{ maxWidth: '100%', borderRadius: 14, background: '#fff' }} />
            ) : a.text == null ? (
              <p className="soft">Este tipo de archivo no se puede previsualizar aquí. Descárgalo o ábrelo desde Finder.</p>
            ) : extension === 'md' ? (
              <Markdown text={a.text} />
            ) : extension === 'csv' ? (
              <Csv text={a.text} />
            ) : (
              <CodeBlock text={a.text} language={extension} />
            )}
          </div>
        )}
      </Load>
    </Layer>
  )
}

function Csv({ text }: { text: string }) {
  const [head, ...rows] = parseCsv(text)
  if (!head) return <p className="soft">El archivo está vacío.</p>
  return (
    <div className="scroll-x">
      <table className="table">
        <thead>
          <tr>
            {head.map((h, i) => (
              <th key={i}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, n) => (
                <td key={n} className={/^-?[\d.,]+$/.test(c) ? 'right' : undefined}>
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
