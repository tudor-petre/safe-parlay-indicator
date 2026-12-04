import { useEffect, useState } from 'react'
import { api, type BoardSummary, type CalRow, type Results } from './api'
import { money, pct, price, shortDate, signed } from './format'
import { Chip, TeamBadge } from './ui'

export function ResultsTab({ settledNote }: { settledNote: string | null }) {
  const [r, setR] = useState<Results | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { api.results().then(setR).catch((e) => setErr(String(e))) }, [])

  if (err) return <p className="p-10 text-center text-r-red">Couldn't load results: {err}</p>
  if (!r) return <p className="p-10 text-center text-mute">Loading…</p>
  const s = r.summary
  return (
    <div className="pb-4">
      <p className="px-6 pt-4 text-xs text-mute">
        Pick log <code className="text-ink-soft">{r.path}</code> · settled from Statz box scores on page load and on Refresh{settledNote ? ` · ${settledNote}` : ''}
      </p>
      {!s ? (
        <p className="p-10 text-center text-mute">No picks logged yet. Open a leg and press <b className="text-ink">LOG PICK</b>.</p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 px-5 pt-4 md:grid-cols-5">
            <Tile label="Record (hit–miss)" value={`${s.hits}–${s.misses}`} />
            <Tile label="Hit rate" value={pct(s.hit_rate)} />
            <Tile label="Staked (1 each)" value={`$${s.staked.toFixed(2)}`} />
            <Tile label="P&L" value={money(s.pnl)} tone={s.pnl >= 0 ? 'good' : 'bad'} />
            <Tile label="P&L per $1" value={s.pnl_per_dollar == null ? '—' : signed(s.pnl_per_dollar, 3)} tone={(s.pnl_per_dollar ?? 0) >= 0 ? 'good' : 'bad'} />
          </div>
          <p className="px-6 pt-2 text-xs text-mute">
            {s.voids} void (LFMP: he didn't play, ≈ refunded; left out of hit rate, P&L per $1 and calibration) · {s.pending} pending
          </p>
          {r.calibration && (
            <div className="mt-4 grid border-y border-line md:grid-cols-2 md:divide-x md:divide-line">
              <Calibration title="Calibration by p (adj)" rows={r.calibration.p_adj} />
              <Calibration title="Calibration by p (raw)" rows={r.calibration.p_raw} />
            </div>
          )}
          <h3 className="px-6 pb-2 pt-5 text-center text-[17px] font-bold">Picks</h3>
          <PicksTable picks={r.picks} />
        </>
      )}
    </div>
  )
}

function Tile({ label, value, tone }: { label: string; value: string; tone?: 'good' | 'bad' }) {
  return (
    <div className="rounded-panel bg-raised px-4 py-3">
      <div className="text-xs text-mute">{label}</div>
      <div className={`mt-1 text-2xl font-extrabold ${tone === 'good' ? 'text-hit' : tone === 'bad' ? 'text-r-red' : ''}`}>{value}</div>
    </div>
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
                  <span className={`inline-block rounded-chip px-1.5 text-xs font-bold ${b.actual >= b.predicted ? 'bg-good-bg text-hit' : 'bg-bad-bg text-r-red'}`}>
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

const STATUS_TONE: Record<string, 'good' | 'bad' | 'mute' | 'accent'> = { hit: 'good', miss: 'bad', 'void (LFMP)': 'mute', pending: 'accent' }

function PicksTable({ picks }: { picks: Results['picks'] }) {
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
                <td className="px-2"><Chip tone={STATUS_TONE[status] ?? 'mute'}>{status}</Chip></td>
                <td className="px-2 text-right font-semibold">{k.actual ?? '—'}</td>
                <td className="px-2 text-right text-mute">{k.minutes ?? '—'}</td>
                <td className={`px-2 text-right font-semibold ${pnl == null ? 'text-mute' : pnl > 0 ? 'text-hit' : pnl < 0 ? 'text-r-red' : ''}`}>{pnl == null ? '—' : signed(pnl, 3)}</td>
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
          <h3 className="mb-2 font-bold text-r-yellow">Statz errors ({errs.length})</h3>
          <ul className="space-y-1">{errs.map(([what, e]) => <li key={what} className="border-t border-line-soft py-1.5"><b>{what}</b>: <span className="text-mute">{e}</span></li>)}</ul>
        </section>
      )}
    </div>
  )
}
