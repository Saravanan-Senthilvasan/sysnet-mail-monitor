import { getApiAccessToken } from '../auth/entra.js'

async function request(path, options = {}) {
  const accessToken = await getApiAccessToken()
  const response = await fetch(path, {
    ...options,
    headers: {
      Accept: 'application/json',
      Authorization: `Bearer ${accessToken}`,
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...options.headers,
    },
  })
  const payload = await response.json()
  if (!response.ok) {
    throw new Error(payload.error?.message ?? payload.detail ?? `Request failed (${response.status}).`)
  }
  return payload
}

export const getDashboard = () => request('/api/v1/dashboard')
export const getDeliveries = (params = {}) => {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value))
  return request(`/api/v1/deliveries?${query.toString()}`)
}
export const getHistory = () => request('/api/v1/history')

export const acknowledgeDelivery = (delivery) => request(`/api/v1/deliveries/${encodeURIComponent(delivery.id)}/ack`, {
  method: 'POST',
  headers: { 'Idempotency-Key': crypto.randomUUID() },
  body: JSON.stringify({ expectedVersion: delivery.version }),
})

export const reopenDelivery = (entry, reason) => request(`/api/v1/deliveries/${encodeURIComponent(entry.deliveryId)}/reopen`, {
  method: 'POST',
  body: JSON.stringify({ expectedVersion: entry.version, reason }),
})
