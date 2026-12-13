import React, { useEffect, useState } from 'react'

const day = iso => iso
  ? new Date(`${iso}T00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
  : 'Not set'

function useLoad(api, path) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { api(path).then(setData).catch(e => setError(e.message)) }, [path])
  return [data, error]
}

// Everyone in one department. Click a person to open their profile.
export function PeopleList({ api, role, me, open }) {
  const [people, error] = useLoad(api, '/people')
  if (error) return <p className="error">{error}</p>
  if (!people) return <p>Loading…</p>
  return (
    <div className="people">
      {people.filter(p => p.role === role).map(p =>
        <button key={p.id} className="person" onClick={() => open(p)}>
          <span className="avatar">{p.name[0]}</span>
          <span><strong>{p.name}{p.id === me && ' (you)'}</strong>
            <small>{p.title}</small><small>{p.code}</small></span>
        </button>)}
    </div>
  )
}

export function Profile({ api, id, me, open, back }) {
  const [p, error] = useLoad(api, `/people/${id}`)
  if (error) return <p className="error">{error}</p>
  if (!p) return <p>Loading…</p>
  const details = [
    ['Name', p.name],
    ['Employee ID', p.code],
    ['Designation', p.title],
    ['Department', p.department],
    ['Date of joining', day(p.joined)],
    ['Reporting manager', p.manager
      ? <button className="link" onClick={() => open(p.manager)}>{p.manager.name}</button>
      : 'Head office'],
    ['Work email', p.email || 'Not set'],
    ['Work location', p.location || 'Not set'],
    ...(p.skills.length ? [['Skills', p.skills.map(s => s[0].toUpperCase() + s.slice(1)).join(', ')]] : []),
  ]
  return (
    <div className="profile">
      <button onClick={() => back(p.role)}>← All in {p.department}</button>
      <div className="banner profile-head">
        <span className="avatar big">{p.name[0]}</span>
        <div><h1>{p.name}</h1><p>{p.title} · {p.code}</p></div>
      </div>
      <div className="panel">
        <h3>Employee details</h3>
        <dl className="details">
          {details.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
        </dl>
      </div>
      {p.leave_balance !== undefined && <div className="panel">
        <h3>Private details</h3>
        <p className="muted">Only {p.id === me ? 'you' : p.name} and HR can see this.</p>
        <dl className="details"><div><dt>Leave balance</dt><dd>{p.leave_balance} days</dd></div></dl>
      </div>}
    </div>
  )
}
