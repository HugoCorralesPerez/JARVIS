import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Source } from '../lib/types'
import { Markdown } from '../ui/markdown'

const html = (text: string, sources?: Source[]) => renderToStaticMarkup(<Markdown text={text} sources={sources} cite={(s) => <cite>{s.n}</cite>} />)
const source = (n: number) => ({ n }) as Source

describe('citas', () => {
  it('convierte en fuente solo los números que existen', () => {
    expect(html('Sale a 4.200 € [1] y no [7].', [source(1)])).toContain('<cite>1</cite> y no [7].')
  })
  it('separa las citas agrupadas', () => {
    expect(html('Dato [1, 2].', [source(1), source(2)])).toContain('<cite>1</cite><cite>2</cite>')
  })
  it('no toca el código ni los enlaces', () => {
    const out = html('Usa `lista[1]` y [uno](https://ejemplo.es).', [source(1)])
    expect(out).not.toContain('<cite>')
    expect(out).toContain('lista[1]')
  })
})

describe('contenido no fiable', () => {
  it('nunca ejecuta HTML escrito en una respuesta o un documento', () => {
    const out = html('Hola <script>alert(1)</script> <img src=x onerror=alert(1)>')
    expect(out).not.toMatch(/<script|<img/)
  })
  it('anula las direcciones peligrosas', () => {
    expect(html('[pulsa](javascript:alert(1))')).not.toContain('javascript:')
    expect(html('[pulsa](data:text/html;base64,AAAA)')).not.toContain('data:text')
  })
  it('no carga imágenes de fuera: avisarían a su servidor', () => {
    const out = html('![gráfico](https://rastreador.example/p.png)')
    expect(out).not.toContain('rastreador.example')
    expect(out).toContain('gráfico')
    expect(html('![gráfico](/api/artifacts/1/file)')).toContain('src="/api/artifacts/1/file"')
  })
  it('abre los enlaces fuera sin dar acceso a esta ventana', () => {
    expect(html('[web](https://ejemplo.es)')).toMatch(/target="_blank" rel="noreferrer noopener"/)
  })
})

it('dibuja tablas y código con su lenguaje', () => {
  const out = html('| a | b |\n|---|---|\n| 1 | 2 |\n\n```python\nprint(1)\n```')
  expect(out).toContain('<table>')
  expect(out).toContain('<span>python</span>')
})
