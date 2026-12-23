import { Check, Copy, ImageOff } from 'lucide-react'
import { memo, type ReactNode, useMemo, useState } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import rehypeHighlight from 'rehype-highlight'
import remarkGfm from 'remark-gfm'
import type { Source } from '../lib/types'
import { copy, IconButton } from '.'

interface Node {
  type: string
  value?: string
  url?: string
  children?: Node[]
}

/** Convierte «[2]» y «[1, 3]» en enlaces a sus fuentes, solo si existen y fuera de código y enlaces. */
export function citations(known: Set<number>) {
  const text = (value: string): Node => ({ type: 'text', value })
  const walk = (node: Node) => {
    if (!node.children || node.type === 'link') return
    node.children = node.children.flatMap((child): Node[] => {
      if (child.type !== 'text') {
        walk(child)
        return [child]
      }
      return child
        .value!.split(/(\[\d{1,2}(?:\s*,\s*\d{1,2})*\])/)
        .filter(Boolean)
        .flatMap((part) => {
          const numbers = /^\[[\d,\s]+\]$/.test(part) ? part.slice(1, -1).split(',').map(Number) : []
          if (!numbers.length || !numbers.every((n) => known.has(n))) return [text(part)]
          return numbers.map((n) => ({ type: 'link', url: `#fuente-${n}`, children: [text(String(n))] }))
        })
    })
  }
  return () => walk
}

export function CodeBlock({ text, language, children }: { text: string; language?: string; children?: ReactNode }) {
  const [done, setDone] = useState(false)
  return (
    <div className="code">
      <header>
        <span>{language}</span>
        <IconButton
          icon={done ? Check : Copy}
          label={done ? 'Copiado' : 'Copiar código'}
          size="s"
          onClick={() => {
            void copy(text)
            setDone(true)
            setTimeout(() => setDone(false), 1600)
          }}
        />
      </header>
      <pre tabIndex={0}>{children ?? text}</pre>
    </div>
  )
}

const textOf = (node: any): string => node?.value ?? node?.children?.map(textOf).join('') ?? ''

interface Props {
  text: string
  sources?: Source[]
  cite?: (source: Source) => ReactNode
}
export const Markdown = memo(function Markdown({ text, sources, cite }: Props) {
  const [remark, components] = useMemo(() => {
    const byNumber = new Map((sources ?? []).map((s) => [s.n, s]))
    const parts: Components = {
      pre: ({ node, children }) => {
        const code: any = node?.children[0]
        const language = String(code?.properties?.className ?? '').match(/language-(\w+)/)?.[1]
        return (
          <CodeBlock text={textOf(code)} language={language}>
            {children}
          </CodeBlock>
        )
      },
      a: ({ href = '', children }) => {
        const source = byNumber.get(Number(href.match(/^#fuente-(\d+)$/)?.[1]))
        if (source && cite) return cite(source)
        return (
          <a href={href} target="_blank" rel="noreferrer noopener" title={href}>
            {children}
          </a>
        )
      },
      // Una imagen remota avisaría a su servidor de que has leído el texto: no se carga.
      img: ({ src, alt }) =>
        typeof src === 'string' && src.startsWith('/api/') ? (
          <img src={src} alt={alt ?? ''} />
        ) : (
          <span className="chip">
            <ImageOff /> {alt || 'Imagen externa no cargada'}
          </span>
        ),
    }
    return [[remarkGfm, citations(new Set(byNumber.keys()))], parts] as const
  }, [sources, cite])
  return (
    <div className="prose">
      <ReactMarkdown remarkPlugins={remark as any} rehypePlugins={[rehypeHighlight]} components={components}>
        {text}
      </ReactMarkdown>
    </div>
  )
})
