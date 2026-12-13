import { useEffect, useState } from 'react'

const hoursOf = s => (new Date(s.end) - new Date(s.start)) / 36e5
const money = n => `₹${n.toLocaleString('en-IN')}`
const count = (list, test) => list.filter(test).length
// state colours, always shown with a text label
const stateColour = {
  scheduled: '#0aac23', payroll_approved: '#0aac23', offered: '#fbb315', submitted: '#fbb315',
  pending: '#f18a59', manager_approved: '#338ced', open: '#dc3c3d', rejected: '#dc3c3d',
}

function totals(list, key, value) {
  const out = {}
  list.forEach(x => { out[key(x)] = (out[key(x)] || 0) + value(x) })
  return Object.entries(out)
}

function Bars({ title, rows, format }) {
  const max = Math.max(1, ...rows.map(r => r[1]))
  return (
    <div className="panel wide">
      <h3>{title}</h3>
      {rows.length === 0 && <p className="muted">Nothing to show yet.</p>}
      {rows.map(([name, value]) => (
        <div className="bar" key={name} title={`${name}: ${format(value)}`}>
          <span>{name}</span>
          <div><i style={{ width: `${(value / max) * 100}%` }} /></div>
          <b>{format(value)}</b>
        </div>
      ))}
    </div>
  )
}

function Donut({ title, rows }) {
  const total = rows.reduce((sum, r) => sum + r[1], 0)
  let from = 0
  const stops = rows.flatMap(([state, n]) => {
    const to = from + (n / total) * 100
    const gap = rows.length > 1 ? 0.6 : 0
    const stop = [`${stateColour[state]} ${from}% ${to - gap}%`, `#161c31 ${to - gap}% ${to}%`]
    from = to
    return stop
  })
  return (
    <div className="panel">
      <h3>{title}</h3>
      {total === 0 ? <p className="muted">Nothing to show yet.</p> : <>
        <div className="donut" style={{ background: `conic-gradient(${stops.join(', ')})` }}><span>{total}</span></div>
        {rows.map(([state, n]) =>
          <div className="legend" key={state}><i style={{ background: stateColour[state] }} />{state.replace('_', ' ')}<b>{n}</b></div>)}
      </>}
    </div>
  )
}

export default function Dashboard({ user, api, go }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const role = user.role

  useEffect(() => {
    const get = (path, when) => when ? api(path) : Promise.resolve(null)
    const load = () => Promise.all([
      get('/shifts', role !== 'payroll'),
      get('/leave', role !== 'payroll'),
      get('/expenses', role !== 'hr'),
      get('/team', role === 'hr'),
      get('/notifications', role === 'manager'),
    ]).then(([shifts, leave, expenses, team, activity]) => setData({ shifts, leave, expenses, team, activity }))
      .catch(e => setError(e.message))
    load()
    addEventListener('shiftly:change', load)
    return () => removeEventListener('shiftly:change', load)
  }, [])

  if (error) return <p className="error">{error}</p>
  if (!data) return <p>Loading…</p>
  const { shifts, leave, expenses, team, activity } = data
  const first = user.name.split(' ')[0]
  const mine = shifts?.filter(s => s.employee_id === user.id)
  const byState = list => totals(list, x => x.status, () => 1)
  const perPerson = () => totals(shifts.filter(s => s.employee), s => s.employee, hoursOf)
    .sort((a, b) => b[1] - a[1])
  const hrs = n => `${n} hours`

  let tiles, bars, donut
  if (role === 'manager') {
    tiles = [
      ['Open shifts', count(shifts, s => s.status === 'open'), 'red', 'Shifts'],
      ['Swaps to approve', count(shifts, s => s.status === 'pending'), 'amber', 'Shifts'],
      ['Leave to approve', count(leave.requests, r => r.status === 'pending'), 'violet', 'Leave'],
      ['Claims to review', count(expenses, x => x.status === 'submitted'), 'blue', 'Expenses'],
    ]
    bars = <Bars title="Hours booked per person" rows={perPerson()} format={hrs} />
    donut = <Donut title="Shift status" rows={byState(shifts)} />
  } else if (role === 'hr') {
    tiles = [
      ['Staff members', team.length, 'blue', 'Leave'],
      ['Leave requests', leave.requests.length, 'violet', 'Leave'],
      ['Waiting for manager', count(leave.requests, r => r.status === 'pending'), 'amber', 'Leave'],
      ['Open shifts', count(shifts, s => s.status === 'open'), 'red', 'Shifts'],
    ]
    bars = <Bars title="Leave days left" rows={team.map(p => [p.name, p.leave_balance])} format={n => `${n} days`} />
    donut = <Donut title="Shift status" rows={byState(shifts)} />
  } else if (role === 'payroll') {
    const paid = expenses.filter(x => x.status === 'payroll_approved')
    tiles = [
      ['Waiting for you', count(expenses, x => x.status === 'manager_approved'), 'amber', 'Expenses'],
      ['Approved for payment', money(paid.reduce((n, x) => n + x.amount, 0)), 'green', 'Expenses'],
      ['Waiting for manager', count(expenses, x => x.status === 'submitted'), 'violet', 'Expenses'],
      ['All claims', expenses.length, 'blue', 'Expenses'],
    ]
    bars = <Bars title="Claim amounts per person" rows={totals(expenses, x => x.employee, x => x.amount)} format={money} />
    donut = <Donut title="Claim status" rows={byState(expenses)} />
  } else {
    tiles = [
      ['My shifts', mine.length, 'blue', 'Shifts'],
      ['Shifts up for grabs', count(shifts, s => s.employee_id !== user.id && ['open', 'offered'].includes(s.status)), 'amber', 'Shifts'],
      ['Leave days left', leave.balance, 'green', 'Leave'],
      ['My claims', expenses.length, 'violet', 'Expenses'],
    ]
    bars = <Bars title="My upcoming shifts" format={hrs}
      rows={totals(mine, s => new Date(s.start).toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' }), hoursOf)} />
    donut = <Donut title="My claim status" rows={byState(expenses)} />
  }

  return (
    <>
      <div className="banner">
        <div>
          <h1>Welcome back, {first}! 👋</h1>
          <p>{user.title} · Employee ID {user.code}</p>
          <p>Here is what needs your attention today.</p>
        </div>
      </div>
      <div className="tiles">
        {tiles.map(([label, value, colour, page]) =>
          <button key={label} className={`tile ${colour}`} onClick={() => go(page)}>
            <span>{label}</span><strong>{value}</strong>
          </button>)}
      </div>
      <div className="panels">{bars}{donut}</div>
      {activity && <div className="panel">
        <h3>Recent activity</h3>
        {activity.length === 0 && <p className="muted">No activity yet.</p>}
        {activity.slice(0, 5).map((e, i) =>
          <div className="legend" key={i}><i style={{ background: '#338ced' }} />{e.topic.replace(/[._]/g, ' ')}{e.by && ` by ${e.by}`}<b>{e.at.slice(11, 16)}</b></div>)}
      </div>}
    </>
  )
}
