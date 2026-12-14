import { useEffect, useId, useState } from 'react'
import { searchPlaces } from '../api'
import type { Place } from '../types'

interface Props {
  label: string
  value: Place | null
  onChange: (place: Place | null) => void
  placeholder?: string
}

const MIN_CHARS = 3

/** Text box with place suggestions (Photon). Waits for a pause in typing before searching. */
export function PlaceInput({ label, value, onChange, placeholder }: Props) {
  const id = useId()
  // `query` is what the user is typing; null means "show the chosen place".
  const [query, setQuery] = useState<string | null>(null)
  const [results, setResults] = useState<Place[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [error, setError] = useState('')

  // A place set from outside (example trip, swap) replaces whatever was typed.
  const [shown, setShown] = useState(value)
  if (value !== shown) {
    setShown(value)
    if (value) setQuery(null)
  }

  useEffect(() => {
    if (query === null || query.trim().length < MIN_CHARS) return
    const ctrl = new AbortController()
    const timer = setTimeout(() => {
      searchPlaces(query, ctrl.signal)
        .then((r) => {
          setResults(r)
          setActive(0)
          setOpen(true)
          setError(r.length ? '' : 'No places found')
        })
        .catch((e: Error) => {
          if (e.name !== 'AbortError') setError(e.message)
        })
    }, 350)
    return () => {
      clearTimeout(timer)
      ctrl.abort()
    }
  }, [query])

  const choose = (p: Place) => {
    onChange(p)
    setQuery(null)
    setOpen(false)
    setResults([])
  }

  const listOpen = open && query !== null && results.length > 0

  return (
    <div className="field place">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        value={query ?? value?.label ?? ''}
        placeholder={placeholder}
        autoComplete="off"
        role="combobox"
        aria-expanded={listOpen}
        aria-controls={`${id}-list`}
        onChange={(e) => {
          setQuery(e.target.value)
          setError('')
          if (e.target.value.trim().length < MIN_CHARS) setResults([])
          if (value) onChange(null)
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (!listOpen) return
          if (e.key === 'ArrowDown') setActive((a) => Math.min(results.length - 1, a + 1))
          else if (e.key === 'ArrowUp') setActive((a) => Math.max(0, a - 1))
          else if (e.key === 'Enter') {
            e.preventDefault()
            choose(results[active])
          } else if (e.key === 'Escape') setOpen(false)
        }}
      />
      {listOpen && (
        <ul className="suggestions" id={`${id}-list`} role="listbox">
          {results.map((r, i) => (
            <li
              key={`${r.label}-${i}`}
              role="option"
              aria-selected={i === active}
              className={i === active ? 'active' : ''}
              onMouseDown={(e) => {
                e.preventDefault()
                choose(r)
              }}
            >
              {r.label}
            </li>
          ))}
        </ul>
      )}
      {error && !value && <div className="hint error-text">{error}</div>}
    </div>
  )
}
