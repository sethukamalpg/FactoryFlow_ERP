/** FactoryFlow ERP — Health status response from GET /api/health */
export interface HealthResponse {
  status: 'healthy' | 'degraded'
  app_name: string
  app_version: string
  environment: string
  database_connected: boolean
  database_dialect: string
  database_latency_ms: number | null
  server_time: string
  company: string
  state_code: string
}
