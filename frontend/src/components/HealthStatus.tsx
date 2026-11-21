import { useHealth } from '../hooks/useHealth'

function StatusDot({ ok }: { ok: boolean }) {
  return (
    <span
      className={`inline-block h-3 w-3 rounded-full ${
        ok ? 'bg-(--color-erp-success) animate-pulse' : 'bg-(--color-erp-danger)'
      }`}
    />
  )
}

function MetricRow({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex justify-between items-center py-2.5 border-b border-(--color-erp-border)">
      <span className="text-(--color-erp-muted) text-sm">{label}</span>
      <span className={`text-sm font-medium ${mono ? 'tabular-nums' : ''}`}>{value}</span>
    </div>
  )
}

export default function HealthStatus() {
  const { health, loading, error, lastChecked, refetch } = useHealth()

  return (
    <div className="min-h-screen flex items-center justify-center p-4">
      <div className="w-full max-w-lg bg-(--color-erp-surface) border border-(--color-erp-border) rounded-xl shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-6 py-5 border-b border-(--color-erp-border)">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="flex items-center justify-center h-10 w-10 rounded-lg bg-(--color-erp-accent)/15 text-(--color-erp-accent) font-bold text-lg">
                FF
              </div>
              <div>
                <h1 className="text-lg font-semibold leading-tight">FactoryFlow ERP</h1>
                <p className="text-xs text-(--color-erp-muted)">System Health Monitor</p>
              </div>
            </div>
            <button
              onClick={refetch}
              disabled={loading}
              className="px-3 py-1.5 text-xs font-medium rounded-md bg-(--color-erp-accent)/15 text-(--color-erp-accent) hover:bg-(--color-erp-accent)/25 transition-colors disabled:opacity-50 cursor-pointer"
            >
              {loading ? 'Checking…' : 'Refresh'}
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="px-6 py-4">
          {/* Status Banner */}
          {error ? (
            <div className="flex items-center gap-3 p-4 rounded-lg bg-(--color-erp-danger)/10 border border-(--color-erp-danger)/30 mb-4">
              <StatusDot ok={false} />
              <div>
                <p className="text-sm font-semibold text-(--color-erp-danger)">Connection Failed</p>
                <p className="text-xs text-(--color-erp-muted) mt-0.5">{error}</p>
              </div>
            </div>
          ) : health ? (
            <div className="flex items-center gap-3 p-4 rounded-lg bg-(--color-erp-success)/10 border border-(--color-erp-success)/30 mb-4">
              <StatusDot ok={true} />
              <div>
                <p className="text-sm font-semibold text-(--color-erp-success)">
                  All Systems Operational
                </p>
                <p className="text-xs text-(--color-erp-muted) mt-0.5">
                  PostgreSQL connected • Latency {health.database_latency_ms?.toFixed(2)} ms
                </p>
              </div>
            </div>
          ) : (
            <div className="flex items-center gap-3 p-4 rounded-lg bg-(--color-erp-surface) border border-(--color-erp-border) mb-4 animate-pulse">
              <div className="h-3 w-3 rounded-full bg-(--color-erp-muted)" />
              <p className="text-sm text-(--color-erp-muted)">Connecting to backend…</p>
            </div>
          )}

          {/* Metrics */}
          {health && (
            <div className="space-y-0">
              <MetricRow label="Application" value={health.app_name} />
              <MetricRow label="Version" value={health.app_version} mono />
              <MetricRow label="Environment" value={health.environment} />
              <MetricRow label="Database Dialect" value={health.database_dialect} />
              <MetricRow
                label="DB Latency"
                value={health.database_latency_ms != null ? `${health.database_latency_ms.toFixed(2)} ms` : '—'}
                mono
              />
              <MetricRow label="Company" value={health.company} />
              <MetricRow label="State Code" value={health.state_code} mono />
              <MetricRow
                label="Server Time (UTC)"
                value={new Date(health.server_time).toLocaleString()}
                mono
              />
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3 border-t border-(--color-erp-border) flex items-center justify-between text-xs text-(--color-erp-muted)">
          <span>NIT Trichy CDI • Winter Internship 2026</span>
          <span className="tabular-nums">
            {lastChecked ? `Last checked: ${lastChecked.toLocaleTimeString()}` : 'Polling…'}
          </span>
        </div>
      </div>
    </div>
  )
}
