import { useEffect, useState } from 'react'

const money = list => `₹${list.reduce((n, x) => n + x.amount, 0).toLocaleString('en-IN')}`
const claims = list => `${list.length} claim${list.length === 1 ? '' : 's'}`
const steps = ['Submitted', 'Manager approved', 'Payroll approved']
const reached = { submitted: 1, manager_approved: 2, payroll_approved: 3, rejected: 0 }

export default function Expenses({ user, api }) {
  const [items, setItems] = useState([])
  const [images, setImages] = useState({})
  const [preview, setPreview] = useState('')
  const [error, setError] = useState('')
  const load = () => api('/expenses').then(setItems).catch(e => setError(e.message))
  useEffect(() => {
    load()
    addEventListener('shiftly:change', load)
    return () => removeEventListener('shiftly:change', load)
  }, [])

  async function send(path, body) {
    setError('')
    try { await api(path, { method: 'POST', body }); await load(); return true }
    catch (e) { setError(e.message); return false }
  }
  async function submit(e) {
    e.preventDefault()
    const form = e.target
    if (await send('/expenses', new FormData(form))) { form.reset(); setPreview('') }
  }
  const pick = e => setPreview(e.target.files[0] ? URL.createObjectURL(e.target.files[0]) : '')
  const show = id => api(`/expenses/${id}/receipt`)
    .then(b => setImages(i => ({ ...i, [id]: URL.createObjectURL(b) })))
    .catch(e => setError(e.message))
  async function exportPayroll() {
    setError('')
    try {
      const link = document.createElement('a')
      link.href = URL.createObjectURL(new Blob([await api('/payroll/export')], { type: 'text/xml' }))
      link.download = 'payroll.xml'
      link.click()
    } catch (e) { setError(e.message) }
  }
  const myStep = { manager: 'submitted', payroll: 'manager_approved' }[user.role]
  const staff = user.role === 'employee'
  const waiting = items.filter(x => ['submitted', 'manager_approved'].includes(x.status))
  const approved = items.filter(x => x.status === 'payroll_approved')

  return (
    <section className="expenses">
      {error && <p className="error">{error}</p>}
      <div className="summary">
        <div className="tile blue"><span>Total claimed</span><strong>{money(items)}</strong><small>{claims(items)}</small></div>
        <div className="tile amber"><span>Waiting for approval</span><strong>{money(waiting)}</strong><small>{claims(waiting)}</small></div>
        <div className="tile green"><span>Approved for payment</span><strong>{money(approved)}</strong><small>{claims(approved)}</small></div>
      </div>

      <div className={staff ? 'split' : ''}>
        {staff &&
          <form className="card stack" onSubmit={submit}>
            <h3>New claim</h3>
            <label className="drop">
              {preview ? <img src={preview} alt="Selected receipt" /> : <span>📷 Add a photo of your receipt<small>JPG or PNG, under 5 MB</small></span>}
              <input type="file" name="receipt" accept="image/jpeg,image/png" onChange={pick} required />
            </label>
            <div className="pair">
              <label>Amount (₹) <input type="number" name="amount" min="1" step="0.01" required /></label>
              <label>Category <select name="category"><option value="meal">Meal</option><option value="travel">Travel</option></select></label>
            </div>
            <button className="primary">Submit claim</button>
          </form>}

        <div>
          <div className="panel">
            <h3>How a claim is approved</h3>
            <ol className="flow">
              <li><b>1. You submit</b><small>Photo, amount and category</small></li>
              <li><b>2. Manager checks</b><small>Approves or rejects</small></li>
              <li><b>3. Payroll approves</b><small>Ready for payment</small></li>
            </ol>
          </div>
          <div className="panel">
            <div className="row">
              <h3>{staff ? 'My claims' : 'Team claims'}</h3>
              {user.role === 'payroll' && <button onClick={exportPayroll}>Download payroll file</button>}
            </div>
            {items.length === 0 && <p className="muted">No claims yet. New claims will show here.</p>}
            {items.map(x => (
              <div className="card claim" key={x.id}>
                <div className="row">
                  <strong>₹{x.amount.toFixed(2)} · {x.category}</strong>
                  <span className={`tag ${x.status}`}>{x.status.replace('_', ' ')}</span>
                </div>
                <div>{x.employee} · {x.code}</div>
                <div className="progress">
                  {steps.map((s, i) => <span key={s} className={i < reached[x.status] ? 'done' : ''}>{s}</span>)}
                </div>
                <div className="row">
                  <button onClick={() => show(x.id)}>View receipt</button>
                  {x.status === myStep && <>
                    <button className="primary" onClick={() => send(`/expenses/${x.id}/approve`)}>Approve</button>
                    <button onClick={() => send(`/expenses/${x.id}/reject`)}>Reject</button>
                  </>}
                </div>
                {images[x.id] && <img className="receipt" src={images[x.id]} alt="Receipt" />}
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  )
}
