import React, { Suspense, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import Dashboard from './Dashboard.jsx'
import Health from './Health.jsx'
import { PeopleList, Profile } from './People.jsx'
import { listen } from './live.js'

const tabs = {
  Shifts: React.lazy(() => import('shifts/App')),
  Leave: React.lazy(() => import('leave/App')),
  Expenses: React.lazy(() => import('expenses/App')),
}
// Which pages each role gets. The server enforces the same rules.
const allowed = {
  employee: ['Dashboard', 'Shifts', 'Leave', 'Expenses'],
  manager: ['Dashboard', 'Shifts', 'Leave', 'Expenses', 'Health'],
  payroll: ['Dashboard', 'Expenses'],
  hr: ['Dashboard', 'Shifts', 'Leave'],
}
const departments = [
  { role: 'manager', label: 'Managers', icon: '★' },
  { role: 'employee', label: 'Staff', icon: '●' },
  { role: 'hr', label: 'HR Department', icon: '♥' },
  { role: 'payroll', label: 'Payroll', icon: '₹' },
]
const icons = { Dashboard: '▦', Shifts: '⇄', Leave: '☀', Expenses: '▤', Health: '♡' }
const titles = { Health: 'System health' }
const labelOf = role => departments.find(d => d.role === role).label

// If one micro-frontend fails to load, the others keep working
class Guard extends React.Component {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() { return this.state.failed ? <p className="error">This section could not load.</p> : this.props.children }
}

function Sidebar({ current, onDepartment, user, tab, setTab, onMine, mine, onSignOut, installer }) {
  return (
    <aside>
      <div className="brand"><span className="logo">S</span><span>Shiftly<small>Veltora Retail</small></span></div>
      <h4>Departments</h4>
      {departments.map(d =>
        <button key={d.role} className={d.role === current ? 'item on' : 'item'}
          title={user ? `See the people in ${d.label}` : `Sign in as ${d.label}`}
          onClick={() => (user || d.role !== current) && onDepartment(d.role)}>
          <i>{d.icon}</i>{d.label}
        </button>)}
      {user && <>
        <h4>Menu</h4>
        {allowed[user.role].map(t =>
          <button key={t} className={t === tab ? 'item on' : 'item'} onClick={() => setTab(t)}>
            <i>{icons[t]}</i>{titles[t] || t}
          </button>)}
        <button className={mine ? 'item on' : 'item'} onClick={onMine}><i>◉</i>My profile</button>
        <button className="item out" onClick={onSignOut}><i>⏻</i>Sign out</button>
      </>}
      {installer && <button className="item" onClick={() => installer.prompt()}><i>⤓</i>Install app</button>}
    </aside>
  )
}

function App() {
  const [user, setUser] = useState(null)
  const [tab, setTab] = useState('Dashboard')
  const [department, setDepartment] = useState('employee')
  const [alerts, setAlerts] = useState([])
  const [loginError, setLoginError] = useState('')
  const [toast, setToast] = useState(null)
  const [installer, setInstaller] = useState(null)
  const [viewing, setViewing] = useState({ role: 'employee', id: null })  // People pages

  // "Install app" appears when the browser says this site can be installed
  useEffect(() => {
    const offer = e => { e.preventDefault(); setInstaller(e) }
    const done = () => setInstaller(null)
    addEventListener('beforeinstallprompt', offer)
    addEventListener('appinstalled', done)
    return () => { removeEventListener('beforeinstallprompt', offer); removeEventListener('appinstalled', done) }
  }, [])

  // live updates pushed by the server while someone is signed in
  useEffect(() => {
    setToast(null)
    if (!user) return
    let timer
    const stop = listen(user.token, message => {
      dispatchEvent(new CustomEvent('shiftly:change', { detail: message }))
      if (!message.text && !message.quiet) return
      setToast(t => message.quiet && t ? t : { text: message.text || message.quiet })
      clearTimeout(timer)
      timer = setTimeout(() => setToast(null), 5000)
    })
    return () => { stop(); clearTimeout(timer) }
  }, [user])

  function leaveFor(role) {
    setDepartment(role)
    setLoginError('')
    setUser(null)
  }

  async function api(path, options = {}) {
    const headers = { ...options.headers, Authorization: `Bearer ${user?.token}` }
    if (options.json) {
      headers['Content-Type'] = 'application/json'
      options = { ...options, body: JSON.stringify(options.json) }
    }
    const res = await fetch(`/api${path}`, { ...options, headers })
    if (res.status === 401) setUser(null)
    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      throw new Error(typeof body.detail === 'string' ? body.detail : 'Request failed')
    }
    const type = res.headers.get('content-type') || ''
    if (type.includes('json')) return res.json()
    return type.startsWith('image/') ? res.blob() : res.text()
  }

  useEffect(() => {
    if (user?.role !== 'manager') return setAlerts([])
    const load = () => api('/alerts').then(setAlerts).catch(() => {})
    load()
    const id = setInterval(load, 10000)  // a shift can become "starting soon" with no change
    addEventListener('shiftly:change', load)
    return () => { clearInterval(id); removeEventListener('shiftly:change', load) }
  }, [user])

  async function signIn(e) {
    e.preventDefault()
    setLoginError('')
    try {
      const u = await api('/login', { method: 'POST', json: Object.fromEntries(new FormData(e.target)) })
      if (u.role !== department) throw new Error(`This account is not in ${labelOf(department)}.`)
      setTab('Dashboard')
      setUser(u)
    } catch (err) { setLoginError(err.message) }
  }

  if (!user) return (
    <div className="app">
      <Sidebar current={department} onDepartment={leaveFor} installer={installer} />
      <main className="login">
        <div className="banner">
          <div>
            <h1>Welcome to Veltora Retail</h1>
            <p>Shiftly: shift swaps, leave and expense claims for our whole team.</p>
          </div>
        </div>
        <form className="card stack" onSubmit={signIn} key={department}>
          <h2>{labelOf(department)} sign in</h2>
          {loginError && <p className="error">{loginError}</p>}
          <label>Username <input name="username" autoComplete="username" autoCapitalize="none" required /></label>
          <label>Password <input name="password" type="password" autoComplete="current-password" required /></label>
          <button className="primary">Sign in</button>
        </form>
      </main>
    </div>
  )

  const Current = tabs[tab]
  const name = user.name.split(' ')[0]
  const onPeople = tab === 'People'
  const mine = onPeople && viewing.id === user.id
  function view(role, id = null) {
    setViewing({ role, id })
    setTab('People')
  }
  const openProfile = p => view(p.role, p.id)
  const openMine = () => view(user.role, user.id)
  const heading = !onPeople ? titles[tab] || tab
    : mine ? 'My profile' : viewing.id ? 'Profile' : labelOf(viewing.role)
  return (
    <div className="app">
      <Sidebar current={onPeople && !mine ? viewing.role : null} onDepartment={view} user={user} tab={tab}
        setTab={setTab} onMine={openMine} mine={mine} onSignOut={() => leaveFor(user.role)} installer={installer} />
      <main>
        <header>
          <h2>{heading}</h2>
          <button className="who" title="View my profile" onClick={openMine}><span className="avatar">{name[0]}</span>
            <span><strong>{name}</strong><small>{user.title} · {user.code}</small></span></button>
        </header>
        {alerts.map(a => <p className="alert" key={a.shift_id}>⚠ {a.message}</p>)}
        <Guard key={tab}>
          {tab === 'Dashboard' ? <Dashboard user={user} api={api} go={setTab} />
            : tab === 'Health' ? <Health api={api} />
            : onPeople ? (viewing.id
              ? <Profile key={viewing.id} api={api} id={viewing.id} me={user.id} open={openProfile} back={view} />
              : <PeopleList key={viewing.role} api={api} role={viewing.role} me={user.id} open={openProfile} />)
              : <div className="page"><Suspense fallback={<p>Loading…</p>}><Current user={user} api={api} /></Suspense></div>}
        </Guard>
        {toast && <div className="toast" role="status">🔔 {toast.text}</div>}
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')).render(<App />)

// makes the app installable; browsers only allow this on localhost or HTTPS
if ('serviceWorker' in navigator && window.isSecureContext) navigator.serviceWorker.register('/sw.js').catch(() => {})
