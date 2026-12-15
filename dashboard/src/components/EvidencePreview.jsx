import React, { useEffect, useRef, useState } from 'react'

export default function EvidencePreview({ evidence, onClose }) {
  const dialog = useRef(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const node = dialog.current
    node.showModal()
    return () => node.close()
  }, [])
  return (
    <dialog ref={dialog} className="evidence-preview inspection-details-modal"
      aria-labelledby="evidence-preview-title"
      onCancel={event => { event.preventDefault(); onClose() }}
      onKeyDown={event => event.stopPropagation()}>
      <header>
        <h2 id="evidence-preview-title">Evidência da inspeção {evidence.itemId}</h2>
        <button type="button" autoFocus onClick={onClose} aria-label="Fechar evidência">×</button>
      </header>
      {failed ? <p role="alert">Não foi possível carregar esta evidência. Feche e tente novamente.</p> :
        <img src={evidence.imageUrl} alt={`Evidência completa da inspeção ${evidence.itemId}`}
          onError={() => setFailed(true)} />}
    </dialog>
  )
}

export function EvidenceThumbnail({ src, itemId, onClick }) {
  const [failed, setFailed] = useState(false)
  if (failed) return <span className="table-muted">Miniatura indisponível</span>
  return <button type="button" className="evidence-thumbnail"
    onClick={onClick} aria-label={`Ampliar miniatura do item ${itemId}`}>
    <img src={src} alt={`Inspeção reprovada ${itemId}`} loading="lazy"
      onError={() => setFailed(true)} />
  </button>
}
