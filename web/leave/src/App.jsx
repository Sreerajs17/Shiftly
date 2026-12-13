import { useEffect, useState } from 'react'

// local date as YYYY-MM-DD (toISOString would shift the day in India)
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const pretty = s => new Date(`${s}T00:00`).toLocaleDateString([], { day: 'numeric', month: 'short' })
const total = list => list.reduce((n, r) => n + r.days, 0)

function Calendar({ requests }) {
  const now = new Date()
  const monday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - ((now.getDay() + 6) % 7))
  const days = Array.from({ length: 28 }, (_, i) => new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + i))
  return (
    <div className="cal">
      {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => <div className="head" key={d}>{d}</div>)}
      {days.map(d => {
        const key = iso(d)
        const off = requests.filter(r => r.start <= key && key <= r.end)
        const style = ['day', key < iso(now) && 'past', key === iso(now) && 'today', off.length > 1 && 'low']
        return (
          <div className={style.filter(Boolean).join(' ')} key={key}>
            {d.getDate() === 1 || key === iso(monday) ? pretty(key) : d.getDate()}
            {off.map(r => <span className={r.status} key={r.id}>{r.employee}</span>)}
          </div>
        )
      })}
    </div>
  )
}

export default function Leave({ user, api }) {
  const [data, setData] = useState({ balance: 0, requests: [], warnings: [] })
  const [team, setTeam] = useState([])
  const [range, setRange] = useState({ start: '', end: '' })
  const [error, setError] = useState('')
  const load = () => api('/leave').then(setData).catch(e => setError(e.message))
  useEffect(() => {
    const refresh = () => {
      load()
      if (user.role === 'hr') api('/team').then(setTeam).catch(e => setError(e.message))
    }
    refresh()
    addEventListener('shiftly:change', refresh)
    return () => removeEventListener('shiftly:change', refresh)
  }, [])

  async function send(path, json) {
    setError('')
    try { await api(path, { method: 'POST', json }); await load(); return true }
    catch (e) { setError(e.message); return false }
  }
  async function submit(e) {
    e.preventDefault()
    if (await send('/leave', range)) setRange({ start: '', end: '' })
  }

  const staff = user.role === 'employee'
  const pending = data.requests.filter(r => r.status === 'pending')
  const approved = data.requests.filter(r => r.status === 'approved')
  const chosen = range.start && range.end >= range.start
    ? Math.round((new Date(range.end) - new Date(range.start)) / 864e5) + 1 : 0
  const tiles = staff
    ? [['Days left', data.balance, 'blue'], ['Days waiting', total(pending), 'amber'], ['Days approved', total(approved), 'green']]
    : [['Waiting for approval', pending.length, 'amber'], ['Approved requests', approved.length, 'green'],
       user.role === 'hr' ? ['Staff members', team.length, 'blue'] : ['Days with low coverage', data.warnings.length, 'red']]

  const list = (
    <div className="panel">
      <h3>{staff ? 'My requests' : 'Team requests'}</h3>
      {data.requests.length === 0 && <p className="muted">No leave requests yet.</p>}
      {data.requests.map(r => (
        <div className="card claim" key={r.id}>
          <div className="row"><strong>{r.employee}</strong><span className={`tag ${r.status}`}>{r.status}</span></div>
          <div className="who-line">{r.title} · {r.code}</div>
          <div>{pretty(r.start)} to {pretty(r.end)} ({r.days} {r.days === 1 ? 'day' : 'days'})</div>
          {user.role === 'manager' && r.status === 'pending' &&
            <div className="row">
              <button className="primary" onClick={() => send(`/leave/${r.id}/approve`)}>Approve</button>
              <button onClick={() => send(`/leave/${r.id}/reject`)}>Reject</button>
            </div>}
        </div>
      ))}
    </div>
  )

  return (
    <section className="leave">
      {error && <p className="error">{error}</p>}
      {data.warnings.map(w => <p className="alert" key={w}>Low coverage on {w}</p>)}
      <div className="summary">
        {tiles.map(([label, value, colour]) =>
          <div className={`tile ${colour}`} key={label}><span>{label}</span><strong>{value}</strong></div>)}
      </div>

      {user.role === 'hr' &&
        <div className="panel">
          <h3>Staff records</h3>
          <div className="staff">
            {team.map(p => (
              <div className="card" key={p.code}>
                <div className="row"><strong>{p.name}</strong><span className="tag">{p.code}</span></div>
                <div>{p.title}</div>
                <div className="who-line">Skills: {p.skills.join(', ')} · {p.leave_balance} leave days left</div>
              </div>
            ))}
          </div>
        </div>}

      <div className="split">
        <div>
          {staff &&
            <form className="card stack" onSubmit={submit}>
              <h3>Request leave</h3>
              <div className="pair">
                <label>From <input type="date" name="start" min={iso(new Date())} value={range.start} required
                  onChange={e => setRange({ ...range, start: e.target.value })} /></label>
                <label>To <input type="date" name="end" min={range.start || iso(new Date())} value={range.end} required
                  onChange={e => setRange({ ...range, end: e.target.value })} /></label>
              </div>
              {chosen > 0 && <div className="muted">{chosen} {chosen === 1 ? 'day' : 'days'} selected</div>}
              <button className="primary">Request leave</button>
            </form>}
          {list}
        </div>
        <div className="panel">
          <h3>{staff ? 'My leave calendar' : 'Team leave calendar'}</h3>
          <Calendar requests={data.requests} />
          <p className="who-line">Solid green: approved. Dashed: waiting.{!staff && ' Orange day: two or more people off.'}</p>
        </div>
      </div>
    </section>
  )
}
