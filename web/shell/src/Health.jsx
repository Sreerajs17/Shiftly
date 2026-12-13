import { useEffect, useState } from 'react'

const scanColour = { passed: 'scheduled', 'found issues': 'offered', 'could not run': 'open' }

export default function Health({ api }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    const load = () => api('/system').then(d => { setData(d); setError('') }).catch(e => setError(e.message))
    load()
    const id = setInterval(load, 3000)
    return () => clearInterval(id)
  }, [])

  if (!data) return <p className={error ? 'error' : ''}>{error || 'Loading…'}</p>
  const { services, numbers: n, alerts, history, log, scans } = data
  const busiest = Math.max(1, ...n.per_minute)
  const tiles = [
    ['Requests, last 5 min', n.requests, 'blue'],
    ['Server errors', n.errors, n.errors ? 'red' : 'green'],
    ['95% answered within', `${n.p95} ms`, n.p95 > 800 ? 'amber' : 'green'],
    ['Events delivered', n.events_delivered, 'violet'],
  ]

  return (
    <div className="health">
      {error && <p className="error">{error}</p>}
      {alerts.length === 0 ? <p className="ok">✓ No active alerts</p>
        : alerts.map(a => <p className={a.level === 'critical' ? 'error' : 'alert'} key={a.text}>⚠ {a.text}</p>)}
      <div className="tiles">
        {tiles.map(([label, value, colour]) =>
          <div key={label} className={`tile ${colour}`}><span>{label}</span><strong>{value}</strong></div>)}
      </div>
      <div className="panels">
        <div className="panel wide">
          <h3>Services</h3>
          {services.map(s =>
            <div className="service" key={s.name}>
              <i className={s.up ? 'up' : 'down'} />
              <span><strong>{s.name}</strong><small>{s.use}</small></span>
              <em>{s.running}</em>
              <b>{s.up ? 'up' : 'down'}</b>
            </div>)}
        </div>
        <div className="panel">
          <h3>Requests per minute</h3>
          <div className="columns">
            {n.per_minute.map((v, i) =>
              <span key={i} title={`${v} requests`}><b>{v}</b><i style={{ height: `${(v / busiest) * 100}%` }} />{i === 4 ? 'now' : `${4 - i}m`}</span>)}
          </div>
          <div className="legend">Refused requests<b>{n.rejected}</b></div>
          <div className="legend">Failed sign-ins<b>{n.failed_logins}</b></div>
          <div className="legend">Cache hit rate<b>{n.cache_hit_rate}%</b></div>
          <div className="legend">Database changes captured<b>{n.changes_captured}</b></div>
          <div className="legend">Events waiting<b>{n.backlog}</b></div>
        </div>
      </div>
      <div className="panels">
        <div className="panel wide">
          <h3>Code and security checks{scans && <small> · last run {scans.ran_at}</small>}</h3>
          {!scans && <p className="muted">Not run yet. They start with the app, or double-click CHECK.bat.</p>}
          {scans?.checks.map(c =>
            <div className="check" key={c.name} title={c.detail}>
              <span>{c.name}</span><span className={`tag ${scanColour[c.status]}`}>{c.status}</span>
            </div>)}
        </div>
        <div className="panel">
          <h3>Slowest calls</h3>
          {n.slowest.map(([name, ms]) => <div className="legend" key={name}>{name}<b>{ms} ms</b></div>)}
        </div>
      </div>
      <div className="panel">
        <h3>Live log</h3>
        <div className="log">
          {log.map((l, i) => <div key={i} className={l.level.toLowerCase()}><span>{l.at}</span><span>{l.level}</span><span>{l.text}</span></div>)}
        </div>
      </div>
      {history.length > 0 && <div className="panel">
        <h3>Alert history</h3>
        {history.map(a => <div className="legend" key={a.since + a.text}>{a.text}<b>{a.since.slice(11, 19)}</b></div>)}
      </div>}
    </div>
  )
}
