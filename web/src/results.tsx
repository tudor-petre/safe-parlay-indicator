import { useCallback, useEffect, useState } from 'react'
import { api, type BoardSummary, type CalRow, type Combo, type ComboLeg, type Params, type Results, type Source, type Stat } from './api'
import { ManualLegForm } from './combo'
import { etDateTime, money, pct, price, shortDate, signed } from './format'
import { Button, Chip, Pills, TeamBadge } from './ui'

export function ResultsTab({ settledNote, p, date, stats }: { settledNote: string | null; p: Params; date: string; stats: Stat[] }) {
  const [r, setR] = useState<Results | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [source, setSource] = useState<Source>('all')
  const [showSingle, setShowSingle] = useState(false)
  const load = useCallback(() => { api.results(source).then((x) => { setR(x); setErr(null) }).catch((e) => setErr(String(e))) }, [source])
  useEffect(load, [load])

  if (err && !r) return <p className="p-10 text-center text-bad">Couldn't load results: {err}</p>
  if (!r) return <p className="p-10 text-center text-mute">Loading…</p>
  const s = r.summary
  return (
    <div className="pb-4">
      <p className="px-6 pt-4 text-xs text-mute">
        Combo log <code className="text-ink-soft">{r.paths.combos}</code> + <code className="text-ink-soft">{r.paths.legs}</code> · legs settled from Statz box scores on page load and on Refresh{settledNote ? ` · ${settledNote}` : ''}
      </p>
      {err && <p className="px-6 pt-2 text-xs text-bad">{err}</p>}
      {!s ? (
        <p className="px-10 py-8 text-center text-mute">No combos logged yet. Tick legs on the board (or add manual legs), then press <b className="text-ink">Log as placed</b>.</p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 px-5 pt-4 md:grid-cols-5">
            <Tile label="Record (won–lost)" value={`${s.won}–${s.lost}`} sub={s.lfmp ? `+ ${s.lfmp} settled at LFMP` : undefined} />
            <Tile label="Cost" value={`$${s.cost.toFixed(2)}`} />
            <Tile label="Payout" value={`$${s.payout.toFixed(2)}`} />
            <Tile label="P&L" value={money(s.pnl)} tone={s.pnl >= 0 ? 'good' : 'bad'} />
            <Tile label="ROI" value={s.roi == null ? '—' : `${signed(s.roi * 100)}%`} tone={(s.roi ?? 0) >= 0 ? 'good' : 'bad'} />
          </div>
          <p className="px-6 pt-2 text-xs text-mute">Settled combos only · {s.review} need review · {s.pending} pending</p>
          <h3 className="px-6 pb-2 pt-5 text-center text-[17px] font-bold">Combos</h3>
          <div className="space-y-3 px-4">
            {r.combos.map((c) => <ComboCard key={c.combo_id} c={c} p={p} date={date} stats={stats} onChange={load} />)}
          </div>
        </>
      )}
      <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-line px-6 pt-5">
        <h3 className="text-[17px] font-bold">Leg calibration</h3>
        <Pills compact value={source} onChange={setSource} options={[{ id: 'all', label: 'All legs' }, { id: 'combo', label: 'Combo legs' }, { id: 'single', label: 'Single picks' }]} />
      </div>
      <p className="px-6 pt-1 text-xs text-mute">Every settled hit/miss leg: combo legs and the old single picks. Voids, pending and legs without p are left out.</p>
      <div className="mt-2 grid border-y border-line md:grid-cols-2 md:divide-x md:divide-line">
        <Calibration title="By p (adj)" rows={r.calibration.p_adj} />
        <Calibration title="By p (raw)" rows={r.calibration.p_raw} />
      </div>
      {r.single && (
        <div className="pt-4">
          <button onClick={() => setShowSingle(!showSingle)} className="press-row flex w-full items-center justify-between px-6 py-2 text-left">
            <span className="font-bold">Single picks (history) <span className="ml-2 text-sm font-normal text-mute">{r.single.summary.hits}–{r.single.summary.misses} · P&L per contract {signed(r.single.summary.pnl, 2)} · read-only · <code>{r.paths.single}</code></span></span>
            <span className="text-mute">{showSingle ? '▾' : '▸'}</span>
          </button>
          {showSingle && <div className="reveal"><PicksTable picks={r.single.picks} /></div>}
        </div>
      )}
    </div>
  )
}

function Tile({ label, value, tone, sub }: { label: string; value: string; tone?: 'good' | 'bad'; sub?: string }) {
  return (
    <div className="rounded-panel bg-raised px-4 py-3">
      <div className="text-xs text-mute">{label}</div>
      <div className={`mt-1 text-2xl font-extrabold ${tone === 'good' ? 'text-good' : tone === 'bad' ? 'text-bad' : ''}`}>{value}</div>
      {sub && <div className="text-xs text-mute">{sub}</div>}
    </div>
  )
}

const COMBO_TONE: Record<string, 'good' | 'bad' | 'mute' | 'accent' | 'warn'> = { won: 'good', lost: 'bad', 'settled (LFMP)': 'mute', pending: 'accent', 'needs review': 'warn' }
const LEG_TONE: Record<string, 'good' | 'bad' | 'mute' | 'accent'> = { hit: 'good', miss: 'bad', 'void (LFMP)': 'mute', pending: 'accent' }

function ComboCard({ c, p, date, stats, onChange }: { c: Combo; p: Params; date: string; stats: Stat[]; onChange: () => void }) {
  const [editing, setEditing] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [adding, setAdding] = useState(false)
  const [cost, setCost] = useState(String(c.cost))
  const [mult, setMult] = useState(String(c.multiplier))
  const [note, setNote] = useState(c.note ?? '')
  const [err, setErr] = useState<string | null>(null)
  const run = (pr: Promise<unknown>, after?: () => void) => pr.then(() => { setErr(null); after?.(); onChange() }).catch((e) => setErr(String(e).replace(/^Error: /, '')))
  const save = () => run(api.editCombo(c.combo_id, { cost: Number(cost), multiplier: Number(mult), note }), () => setEditing(false))
  const field = 'w-24 rounded-control bg-raised px-2 py-1 text-right text-sm'
  return (
    <section className="rounded-panel border border-line">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line-soft px-4 py-3">
        <Chip tone={COMBO_TONE[c.status] ?? 'mute'}>{c.status}</Chip>
        <span className="text-sm text-mute">{etDateTime(c.placed_at)} · {c.legs.length} legs</span>
        {editing ? (
          <span className="flex flex-wrap items-center gap-2 text-sm">
            <label className="flex items-center gap-1">$<input aria-label="Cost" inputMode="decimal" value={cost} onChange={(e) => setCost(e.target.value)} className={field} /></label>
            <label className="flex items-center gap-1"><input aria-label="Multiplier" inputMode="decimal" value={mult} onChange={(e) => setMult(e.target.value)} className={field} />x</label>
            <input aria-label="Note" placeholder="note" value={note} onChange={(e) => setNote(e.target.value)} className="rounded-control bg-raised px-2 py-1 text-sm" />
          </span>
        ) : (
          <span className="text-sm">
            <b>${c.cost.toFixed(2)}</b> at <b>{c.multiplier}x</b>
            <span className="text-mute"> · fair {c.fair_multiplier == null ? '—' : `${c.fair_multiplier.toFixed(2)}x`}</span>
            {c.payout != null && <span> · payout <b>${c.payout.toFixed(2)}</b> <span className={(c.pnl ?? 0) >= 0 ? 'text-good' : 'text-bad'}>{money(c.pnl ?? 0)}</span></span>}
            {c.note && <span className="text-mute"> · {c.note}</span>}
          </span>
        )}
        <span className="ml-auto flex items-center gap-2">
          {editing ? (<><Button onClick={() => { setEditing(false); setAdding(false) }}>Done</Button><Button kind="primary" onClick={save}>Save</Button></>)
            : confirmDelete ? (<><span className="text-sm text-bad">Delete this combo and its legs?</span><Button onClick={() => setConfirmDelete(false)}>No</Button>
                <button onClick={() => run(api.deleteCombo(c.combo_id))} className="press rounded-control bg-r-red px-4 py-2 text-sm font-bold text-on-fill">Delete</button></>)
            : (<><Button onClick={() => setEditing(true)}>Edit</Button><Button onClick={() => setConfirmDelete(true)}>Delete</Button></>)}
        </span>
      </div>
      {err && <p className="px-4 pt-2 text-xs text-bad">{err}</p>}
      <div className="overflow-x-auto">
        <table className="w-full whitespace-nowrap text-sm">
          <thead><tr className="text-left text-xs text-mute">
            <th className="px-4 py-2 font-normal">Leg</th><th className="px-2 text-right font-normal">p adj</th><th className="px-2 text-right font-normal">Ask</th>
            <th className="px-2 font-normal">Result</th><th className="px-2 text-right font-normal">Actual</th><th className="px-2 font-normal">Injury</th><th className="px-2 font-normal">Flags / note</th><th />
          </tr></thead>
          <tbody>
            {c.legs.map((l) => <LegRow key={l.leg_no} c={c} l={l} editing={editing} run={run} />)}
          </tbody>
        </table>
      </div>
      {c.same_game.length > 0 && (
        <p className="px-4 pb-1 pt-2 text-xs text-warn">Same game: {c.same_game.map((g) => g.split(':')[1].replace('-', ' / ')).join(', ')}. Those legs are correlated, so the fair multiplier (1 / product of p adj) is approximate.</p>
      )}
      {editing && (
        <div className="px-4 pb-3 pt-2">
          {adding ? <ManualLegForm date={date} stats={stats} submitLabel="Add to combo" onCancel={() => setAdding(false)}
              onResolved={(x) => run(api.addComboLeg(c.combo_id, x.ref, p), () => setAdding(false))} />
            : <button onClick={() => setAdding(true)} className="press text-sm font-semibold text-tab hover:text-accent">+ Add a manual leg</button>}
        </div>
      )}
      <div className="h-2" />
    </section>
  )
}

function LegRow({ c, l, editing, run }: { c: Combo; l: ComboLeg; editing: boolean; run: (p: Promise<unknown>) => void }) {
  const [lfmp, setLfmp] = useState(l.lfmp == null ? '' : String(l.lfmp))
  const isVoid = l.status === 'void (LFMP)'
  return (
    <tr className="border-t border-line-soft">
      <td className="px-4 py-2">
        <span className="inline-flex items-center gap-2"><TeamBadge abbr={l.team} size={22} />
          <span><b>{l.player}</b> {l.stat} {l.line}+ <span className="text-xs text-mute">vs {l.opponent} · {shortDate(l.game_date)}{l.source === 'manual' ? ' · manual' : ''}</span></span>
        </span>
      </td>
      <td className="px-2 text-right">{price(l.p_adj, 3)}</td>
      <td className="px-2 text-right text-mute">{price(l.ask)}</td>
      <td className="px-2">
        <Chip tone={LEG_TONE[l.status] ?? 'mute'}>{l.status}</Chip>
        {isVoid && (
          <span className="ml-2 inline-flex items-center gap-1.5 text-xs">
            <span className="text-mute">LFMP</span>
            <input aria-label={`LFMP for ${l.player}`} inputMode="decimal" value={lfmp} onChange={(e) => setLfmp(e.target.value)} placeholder="0.00"
              className="w-16 rounded-control bg-raised px-1.5 py-0.5 text-right" />
            <button onClick={() => run(api.setLfmp(c.combo_id, l.leg_no, lfmp === '' ? null : Number(lfmp)))} className="press rounded-control bg-raised px-2 py-0.5 font-semibold hover:bg-raised-hover">Confirm</button>
            {l.settlement_px != null && l.lfmp == null && (
              <button onClick={() => setLfmp(String(l.settlement_px))} className="press text-tab hover:text-accent" title="The market's settlementPx from Polymarket US; check it before confirming">
                use market's {price(l.settlement_px)}?
              </button>
            )}
          </span>
        )}
      </td>
      <td className="px-2 text-right font-semibold">{l.actual ?? '—'}</td>
      <td className="px-2">{l.injury}</td>
      <td className="max-w-56 truncate px-2 text-xs text-mute" title={`${l.flags ?? ''} ${l.note ?? ''}`}>{[l.flags, l.note].filter(Boolean).join(' · ') || '—'}</td>
      <td className="px-2 text-right">
        {editing && c.legs.length > 2 && (
          <button onClick={() => run(api.removeComboLeg(c.combo_id, l.leg_no))} aria-label={`Remove ${l.player} from this combo`}
            className="press rounded-control px-2 py-0.5 text-mute hover:bg-raised-hover hover:text-bad">×</button>
        )}
      </td>
    </tr>
  )
}

function Calibration({ title, rows }: { title: string; rows: CalRow[] }) {
  return (
    <div className="px-5 py-4">
      <h3 className="mb-3 text-center text-[17px] font-bold">{title}</h3>
      <table className="w-full text-sm">
        <thead><tr className="text-mute"><th className="py-1.5 text-left font-normal">Bucket</th><th className="text-right font-normal">Picks</th><th className="text-right font-normal">Predicted</th><th className="text-right font-normal">Actual</th><th /></tr></thead>
        <tbody>
          {rows.map((b) => (
            <tr key={b.bucket} className="border-t border-line-soft">
              <td className="py-2 font-semibold">{b.bucket}%</td>
              <td className="text-right">{b.picks}</td>
              <td className="text-right">{pct(b.predicted)}</td>
              <td className="text-right font-semibold">{pct(b.actual)}</td>
              <td className="w-24 pl-3">
                {b.picks > 0 && b.actual != null && b.predicted != null && (
                  <span className={`inline-block rounded-chip px-1.5 text-xs font-bold ${b.actual >= b.predicted ? 'bg-good-bg text-good' : 'bg-bad-bg text-bad'}`}>
                    {signed((b.actual - b.predicted) * 100)} pp
                  </span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}


function PicksTable({ picks }: { picks: NonNullable<Results['single']>['picks'] }) {
  return (
    <div className="overflow-x-auto px-2">
      <table className="w-full whitespace-nowrap text-[14px]">
        <thead>
          <tr className="text-left text-[13px] text-mute">
            <th className="px-2 py-2 font-normal">Game</th><th className="px-2 font-normal">Player</th><th className="px-2 font-normal">Leg</th>
            <th className="px-2 font-normal">Status</th><th className="px-2 text-right font-normal">Actual</th><th className="px-2 text-right font-normal">MIN</th>
            <th className="px-2 text-right font-normal">P&L</th><th className="px-2 text-right font-normal">Cost</th><th className="px-2 text-right font-normal">p adj</th>
            <th className="px-2 text-right font-normal">Edge adj</th><th className="px-2 text-right font-normal">STR</th><th className="px-2 font-normal">Injury</th><th className="px-2 font-normal">Flags / note</th>
          </tr>
        </thead>
        <tbody>
          {picks.map((k, i) => {
            const status = String(k.status)
            const pnl = k.pnl as number | null
            return (
              <tr key={i} className="border-t border-line-soft">
                <td className="px-2 py-2.5 text-mute">{shortDate(String(k.game_date))}</td>
                <td className="px-2"><span className="inline-flex items-center gap-2"><TeamBadge abbr={String(k.team)} size={24} />{k.player}<span className="text-xs text-mute">vs {k.opponent}</span></span></td>
                <td className="px-2 font-semibold">{k.stat} {k.line}+</td>
                <td className="px-2"><Chip tone={LEG_TONE[status] ?? 'mute'}>{status}</Chip></td>
                <td className="px-2 text-right font-semibold">{k.actual ?? '—'}</td>
                <td className="px-2 text-right text-mute">{k.minutes ?? '—'}</td>
                <td className={`px-2 text-right font-semibold ${pnl == null ? 'text-mute' : pnl > 0 ? 'text-good' : pnl < 0 ? 'text-bad' : ''}`}>{pnl == null ? '—' : signed(pnl, 3)}</td>
                <td className="px-2 text-right">{price(k.cost as number, 3)}</td>
                <td className="px-2 text-right">{price(k.p_adj as number, 3)}</td>
                <td className="px-2 text-right">{k.edge_adj == null ? '—' : signed((k.edge_adj as number) * 100)}</td>
                <td className="px-2 text-right">{k.streak}</td>
                <td className="px-2">{k.injury}</td>
                <td className="max-w-56 truncate px-2 text-xs text-mute" title={`${k.flags ?? ''} ${k.note ?? ''}`}>{[k.flags, k.note].filter(Boolean).join(' · ') || '—'}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export function SkippedTab({ board }: { board: BoardSummary | null }) {
  if (!board) return <p className="p-10 text-center text-mute">Loading…</p>
  const errs = Object.entries(board.statz_errors)
  return (
    <div className="space-y-6 px-6 py-5 text-sm">
      <section>
        <h3 className="mb-2 font-bold">Unmatched props <span className="font-normal text-mute">({board.unmatched.length} players)</span></h3>
        {board.unmatched.length === 0 ? <p className="text-mute">Every listed prop matched a Statz player.</p> : (
          <table className="w-full"><tbody>
            {board.unmatched.map((u) => (
              <tr key={`${u.player}-${u.team}-${u.reason}`} className="border-t border-line-soft">
                <td className="py-2"><span className="inline-flex items-center gap-2"><TeamBadge abbr={u.team} size={22} />{u.player}</span></td>
                <td className="text-mute">{u.reason}</td>
                <td className="text-right text-mute">{u.props} props</td>
              </tr>
            ))}
          </tbody></table>
        )}
      </section>
      <section>
        <h3 className="mb-2 font-bold">Skipped markets <span className="font-normal text-mute">({board.skipped_count})</span></h3>
        {board.skipped.length === 0 ? <p className="text-mute">None.</p> : (
          <ul className="space-y-1">{board.skipped.map((s) => <li key={s} className="border-t border-line-soft py-1.5 text-mute"><span className="text-ink">{s.split(': ')[0]}</span>: {s.split(': ').slice(1).join(': ')}</li>)}</ul>
        )}
      </section>
      {errs.length > 0 && (
        <section>
          <h3 className="mb-2 font-bold text-warn">Statz errors ({errs.length})</h3>
          <ul className="space-y-1">{errs.map(([what, e]) => <li key={what} className="border-t border-line-soft py-1.5"><b>{what}</b>: <span className="text-mute">{e}</span><div className="text-warn">→ {board.statz_effects[what]}</div></li>)}</ul>
        </section>
      )}
    </div>
  )
}
