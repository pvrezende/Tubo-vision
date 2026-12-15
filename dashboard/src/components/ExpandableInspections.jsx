import React, { useEffect, useRef, useState } from 'react'

export default function ExpandableInspections({ children }) {
  const [expanded, setExpanded] = useState(false)
  const root = useRef(null)
  const toggle = useRef(null)

  useEffect(() => {
    if (!expanded) return
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const siblings = []
    let branch = root.current
    while (branch && branch !== document.body) {
      for (const sibling of branch.parentElement?.children || []) {
        if (sibling !== branch) {
          siblings.push([sibling, sibling.inert])
          sibling.inert = true
        }
      }
      branch = branch.parentElement
    }
    toggle.current?.focus()
    const onKey = (event) => {
      // The evidence dialog owns Escape and focus while it is open.
      if (root.current?.querySelector('.inspection-details-modal')) return
      if (event.key === 'Escape') {
        event.preventDefault()
        setExpanded(false)
      }
      if (event.key === 'Tab') {
        const nodes = [...root.current.querySelectorAll(
          'button:not(:disabled),select:not(:disabled),input:not(:disabled),a[href],[tabindex="0"]'
        )].filter(node => node.getClientRects().length)
        const first = nodes[0]
        const last = nodes[nodes.length - 1]
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault()
          last?.focus()
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault()
          first?.focus()
        }
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = previousOverflow
      siblings.forEach(([node, inert]) => { node.inert = inert })
      document.removeEventListener('keydown', onKey)
      toggle.current?.focus()
    }
  }, [expanded])

  return (
    <div ref={root} className={expanded ? 'inspection-expanded' : 'inspection-expandable'}
      role={expanded ? 'dialog' : undefined}
      aria-modal={expanded ? true : undefined}
      aria-label={expanded ? 'Resultados das inspeções em tela cheia' : undefined}>
      <div className="inspection-expand-toolbar">
        {expanded && <strong>Resultados das inspeções</strong>}
        <button ref={toggle} type="button" className="dashboard-results-back"
          onClick={() => setExpanded(value => !value)}>
          {expanded ? 'Fechar tela cheia (Esc)' : 'Ampliar inspeções'}
        </button>
      </div>
      {children}
    </div>
  )
}
