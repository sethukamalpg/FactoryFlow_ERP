import { useState, useEffect, useCallback } from 'react'
import type { HealthResponse } from '../types'

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api'
const POLL_INTERVAL_MS = 15_000

/** Fetches health from backend and auto-polls every 15s. */
export function useHealth() {
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [lastChecked, setLastChecked] = useState<Date | null>(null)

  const fetchHealth = useCallback(async () => {
    try {
      setLoading(true)
      setError(null)
      const res = await fetch(`${API_BASE}/health`)
      if (!res.ok) throw new Error(`HTTP ${res.status}: ${res.statusText}`)
      const data: HealthResponse = await res.json()
      setHealth(data)
      setLastChecked(new Date())
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Connection failed')
      setHealth(null)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchHealth()
    const id = setInterval(fetchHealth, POLL_INTERVAL_MS)
    return () => clearInterval(id)
  }, [fetchHealth])

  return { health, loading, error, lastChecked, refetch: fetchHealth }
}
