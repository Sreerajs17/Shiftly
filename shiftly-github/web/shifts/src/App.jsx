import { useEffect, useState } from 'react'

const when = s => new Date(s).toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

export default function Shifts({ user, api }) {
  const [shifts, setShifts] = useState([])
  const [cover, setCover] = useState({})
  const [error, setError] = useState('')
  const load = () => api('/shifts').then(setShifts).catch(e => setError(e.message))
  useEffect(() => {
    load()
    addEventListener('shiftly:change', load)
    return () => removeEventListener('shiftly:change', load)
  }, [])

  async function act(path) {
    setError('')
    try { await api(path, { method: 'POST' }); await load() } catch (e) { setError(e.message) }
  }
  const suggest = id => api(`/shifts/${id}/cover`).then(r => setCover(c => ({ ...c, [id]: r })))
  const manager = user.role === 'manager'
  const visible = shifts.filter(s => manager || user.role === 'hr' || s.employee_id === user.id || s.claimed_by === user.name || ['open', 'offered'].includes(s.status))

  return (
    <section>
      {error && <p className="error">{error}</p>}
      {visible.map(s => (
        <div className="card" key={s.id}>
          <div className="row"><strong>{when(s.start)}</strong><span className={`tag ${s.status}`}>{s.status}</span></div>
          <div>{s.employee || 'Unassigned'} · Skill needed: {s.cert}{s.claimed_by && ` · claimed by ${s.claimed_by}`}</div>
          <div className="row">
            {user.role === 'employee' && s.employee_id === user.id && s.status === 'scheduled' &&
              <button onClick={() => act(`/shifts/${s.id}/offer`)}>Offer this shift</button>}
            {user.role === 'employee' && s.employee_id !== user.id && ['open', 'offered'].includes(s.status) &&
              <button className="primary" onClick={() => act(`/shifts/${s.id}/claim`)}>Claim</button>}
            {manager && s.status === 'pending' && <>
              <button className="primary" onClick={() => act(`/shifts/${s.id}/approve`)}>Approve swap</button>
              <button onClick={() => act(`/shifts/${s.id}/reject`)}>Reject</button>
            </>}
            {manager && ['open', 'offered'].includes(s.status) &&
              <button onClick={() => suggest(s.id)}>Find cover</button>}
          </div>
          {cover[s.id]?.map(c => (
            <div key={c.name}>{c.problems.length ? '✗' : '✓'} {c.name}: {c.problems.join('; ') || `eligible, ${c.week_hours} hours already booked that week`}</div>
          ))}
        </div>
      ))}
    </section>
  )
}
