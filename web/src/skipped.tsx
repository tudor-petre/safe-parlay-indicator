import { type BoardSummary } from './api'
import { TeamBadge } from './ui'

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
      <section>
        <h3 className="mb-2 font-bold">Kalshi matching <span className="font-normal text-mute">(price comparison only)</span></h3>
        {board.sources.Kalshi ? <p className="text-bad">Kalshi didn't load: {board.sources.Kalshi}. Kalshi prices show ?.</p>
          : !('Kalshi' in board.sources) ? <p className="text-mute">Not fetched (no Polymarket props).</p> : (
          <>
            <ul className="space-y-1">
              {Object.entries(board.kalshi_counts).map(([why, n]) => (
                <li key={why} className="flex justify-between border-t border-line-soft py-1.5"><span className={why === 'matched' ? 'text-ink' : 'text-mute'}>{why}</span><span>{n}</span></li>
              ))}
            </ul>
            <p className="mt-2 text-xs text-mute">Exact matches only: same game, team, player, stat and line. Never guessed.{board.kalshi_skipped ? ` ${board.kalshi_skipped} Kalshi markets couldn't be read.` : ''}</p>
          </>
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
