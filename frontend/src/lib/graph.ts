/** Operaciones sobre grafos dirigidos sin ciclos: los flujos de Automation y los planes de las misiones. */
export interface Link {
  source: string
  target: string
}

/** ¿Se puede llegar de un nodo a otro? Sirve para impedir bucles antes de crearlos. */
export function reaches(links: Link[], from: string, to: string): boolean {
  const seen = new Set<string>()
  const queue = [from]
  for (let current = queue.pop(); current; current = queue.pop()) {
    if (current === to) return true
    for (const link of links)
      if (link.source === current && !seen.has(link.target)) {
        seen.add(link.target)
        queue.push(link.target)
      }
  }
  return false
}

/** Coloca cada nodo en la columna de su turno, de izquierda a derecha, y centra las columnas cortas. */
export function tidy(ids: string[], links: Link[], gap: { x: number; y: number }): Record<string, { x: number; y: number }> {
  const depth: Record<string, number> = {}
  const visit = (id: string, level: number, trail: string[]) => {
    if (trail.includes(id) || (depth[id] ?? -1) >= level) return
    depth[id] = level
    for (const link of links) if (link.source === id) visit(link.target, level + 1, [...trail, id])
  }
  for (const id of ids) if (!links.some((l) => l.target === id)) visit(id, 0, [])
  const columns: string[][] = []
  for (const id of ids) (columns[depth[id] ?? 0] ??= []).push(id)
  const tallest = Math.max(1, ...columns.map((c) => c?.length ?? 0))
  return Object.fromEntries(columns.flatMap((column, x) => (column ?? []).map((id, i) => [id, { x: x * gap.x, y: (i + (tallest - column.length) / 2) * gap.y }])))
}
