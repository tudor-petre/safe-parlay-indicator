import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type BoardSummary, type Config, type Leg, type LegsResponse, type Params, type Picked } from './api'
import { BoardTable, Featured, FilterPanel, Games } from './board'
import { ComboPanel } from './combo'
import { LegDetailView } from './detail'
import { ResultsTab, SkippedTab } from './results'
import { addDays, etTime, longDate } from './format'
import { Button, Card, Chip, Pills, PricingProgress, Tabs } from './ui'

type Tab = 'board' | 'results' | 'skipped'

export default function App() {
  const [cfg, setCfg] = useState<Config | null>(null)
  const [p, setP] = useState<Params | null>(null)
  const [date, setDate] = useState<string | null>(null)
  const [dateNote, setDateNote] = useState<string | null>(null)
  const [board, setBoard] = useState<BoardSummary | null>(null)
  const [legs, setLegs] = useState<LegsResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [scoring, setScoring] = useState(false)  // legs request in flight
  const [apiError, setApiError] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('board')
  const [open, setOpen] = useState<Leg | null>(null)
  const [picked, setPicked] = useState<Picked[]>([])  // legs the user ticked or typed in, for the combo checker
  const [settled, setSettled] = useState<{ settled: number; errors: Record<string, string> } | null>(null)
  const seq = useRef(0)
  const boardSeq = useRef(0)  // only the newest refresh may land (dates can change faster than fetches finish)

  // Page load: config, default slate date, and settle logged picks whose games have finished.
  useEffect(() => {
    api.config().then((c) => { setCfg(c); setP(c.defaults) }).catch((e) => setApiError(String(e)))
    api.defaultDate().then((d) => { setDate(d.date); setDateNote(d.error) }).catch((e) => setApiError(String(e)))
    api.settle().then(setSettled).catch((e) => setSettled({ settled: 0, errors: { API: String(e) } }))
  }, [])

  // A fresh fetch: on load, on Refresh and when the date changes.
  const refresh = useCallback((d: string) => {
    const mine = ++boardSeq.current
    setLoading(true)
    setLegs(null)
    setOpen(null)
    setPicked((old) => old.filter((x) => x.ref.manual))  // a new refresh: board ticks belong to the old one
    setP((old) => (old ? { ...old, game: null } : old))
    api.newBoard(d)
      .then((b) => { if (mine === boardSeq.current) { setBoard(b); setApiError(null) } })
      .catch((e) => { if (mine === boardSeq.current) setApiError(String(e)) })
      .finally(() => { if (mine === boardSeq.current) setLoading(false) })
  }, [])
  useEffect(() => { if (date) refresh(date) }, [date, refresh])

  // Re-score the same fetch whenever a filter changes (debounced for sliders).
  useEffect(() => {
    if (!board || !p) return
    const mine = ++seq.current
    const t = setTimeout(() => {
      setScoring(true)
      api.legs(board.id, p)
        .then((r) => { if (mine === seq.current) setLegs(r) })
        .catch((e) => { if (mine === seq.current) setApiError(String(e)) })
        .finally(() => { if (mine === seq.current) setScoring(false) })
    }, 150)
    return () => clearTimeout(t)
  }, [board, p])

  const set = (patch: Partial<Params>) => setP((old) => (old ? { ...old, ...patch } : old))
  const tick = (l: Leg) => {
    if (!board) return
    const key = `${board.id}:${l.market_slug}`
    setPicked((old) => old.some((x) => x.key === key) ? old.filter((x) => x.key !== key)
      : [...old, { key, ref: { board_id: board.id, slug: l.market_slug }, leg: l }])
  }
  const onRefresh = () => {
    if (!date) return
    refresh(date)
    api.settle().then(setSettled).catch(() => {})
  }

  if (!cfg || !p || !date) {
    return <Shell><Card className="p-10 text-center text-mute">{apiError ? <span className="text-bad">API unreachable: {apiError}</span> : 'Loading…'}</Card></Shell>
  }

  const polyOk = board?.sources.Polymarket == null
  const emptySlate = board && polyOk && board.prop_count === 0
  // When a source failed, say so instead of implying the filters removed everything.
  const blocked = !board ? null
    : !polyOk ? 'No legs: the Polymarket request failed (see above).'
    : board.sources.Statz ? 'No legs: Statz failed, so no stats to score props with (see above).'
    : board.prop_count === 0 ? 'No legs: no props are listed for this date yet.'
    : null

  return (
    <Shell>
      <Header board={board} loading={loading} onRefresh={onRefresh} date={date} onDate={setDate} />
      {apiError && <Banner tone="bad">API error: {apiError}</Banner>}
      {dateNote && <Banner tone="warn">Couldn't work out the next slate ({dateNote}); showing today.</Banner>}
      {board && Object.keys(board.simulations).length > 0 && (
        <Banner tone="warn">DEBUG: simulated failures active (SPI_DEBUG): {Object.values(board.simulations).join('; ')}</Banner>
      )}
      {board && Object.entries(board.sources).map(([name, err]) => err && <Banner key={name} tone="bad"><b>{name} failed:</b> {err}</Banner>)}
      {board && board.unpublished.length > 0 && (
        <p className="px-1 text-sm text-mute">
          Statz {board.unpublished.map((u) => (u === 'projection' ? 'player projections' : 'win probabilities')).join(' and ')} not published for this slate yet: the {board.unpublished.map((u) => (u === 'projection' ? 'projection' : 'blowout')).join(' and ')} check{board.unpublished.length > 1 ? 's are' : ' is'} off on every leg until Statz posts them.
        </p>
      )}
      {settled && Object.entries(settled.errors).map(([what, err]) => (
        <Banner key={what} tone="warn">Settlement couldn't read <b>{what}</b>: {err} (those picks stay pending)</Banner>
      ))}

      {open && board ? (
        <LegDetailView boardId={board.id} slug={open.market_slug} p={p} onBack={() => setOpen(null)} />
      ) : (
      <div className="grid gap-4 lg:grid-cols-[340px_minmax(0,1fr)]">
        <div className="space-y-4">
          <ComboPanel picked={picked} onRemove={(k) => setPicked((old) => old.filter((x) => x.key !== k))}
            onAdd={(x) => setPicked((old) => old.some((y) => y.key === x.key) ? old : [...old, x])} onClear={() => setPicked([])}
            p={p} date={date} stats={cfg.stats} />
          <Featured leg={legs?.featured ?? null} p={p} onOpen={setOpen}
            blocked={blocked ?? (loading ? <PricingProgress label="Loading the slate…" />
              : !legs && scoring ? <PricingProgress label="Scoring legs…" />
              : legs?.passing === 0 ? 'No legs pass your current filters' : null)} blockedIsError={!!blocked && !emptySlate} />
          <Games games={board?.games ?? []} known={board?.games_known ?? false} blocked={blocked} blockedIsError={!emptySlate} date={date} selected={p.game}
            onSelect={(g) => set({ game: g })} onShiftDate={(n) => setDate((d) => (d ? addDays(d, n) : d))} />
        </div>

        <Card className="min-w-0">
          <Tabs<Tab> value={tab} onChange={setTab} tabs={[
            { id: 'board', label: 'Board' },
            { id: 'results', label: 'Results' },
            { id: 'skipped', label: `Skipped${board ? ` (${board.skipped_count + board.unmatched.length})` : ''}` },
          ]} />
          {tab === 'board' && (
            <>
              <div className="flex justify-center pt-4">
                <Pills value={p.stat} onChange={(v) => set({ stat: v })}
                  options={[{ id: 'All', label: 'All' }, ...cfg.stats.map((s) => ({ id: s, label: s }))]} />
              </div>
              <FilterPanel p={p} set={set} cfg={cfg} />
              {emptySlate ? (
                <div className="p-10 text-center">
                  <p className="mb-4 text-mute">No NBA player props are listed on Polymarket US for {longDate(date)} yet. They usually appear about a day before the games.</p>
                  <Button kind="primary" onClick={() => setDate(addDays(date, -1))}>Show {longDate(addDays(date, -1))}</Button>
                </div>
              ) : !legs ? (
                <p className="p-10 text-center text-mute">{loading ? 'Fetching Polymarket US props and Statz stats…'
                  : board && !polyOk ? 'No legs: Polymarket failed (see above).'
                  : scoring ? <PricingProgress label="Scoring legs…" />
                  : 'Loading…'}</p>
              ) : (
                <>
                  <div className="flex items-baseline justify-between px-6 pb-1 pt-4">
                    <h3 className="text-lg font-bold">{legs.legs.length} leg{legs.legs.length === 1 ? '' : 's'}
                      <span className="ml-2 text-sm font-normal text-mute">of {legs.total_matched} matched props{p.game ? ` · ${p.game.replace('-', ' @ ')}` : ''}</span>
                    </h3>
                    <span className="text-xs text-mute">{scoring ? 'updating…' : 'edge = p − (best ask + fee) · tick legs to check a combo · click a row for detail'}</span>
                  </div>
                  {legs.legs.length ? <BoardTable legs={legs.legs} p={p} rankBy={p.rank_by} onOpen={setOpen}
                    ticked={new Set(picked.map((x) => x.key))} tickKey={(l) => `${board?.id}:${l.market_slug}`} onTick={tick} />
                    : <p className={`p-10 text-center ${blocked ? 'text-bad' : 'text-mute'}`}>{blocked ?? 'No legs pass the current filters.'}</p>}
                </>
              )}
            </>
          )}
          {tab === 'results' && <ResultsTab key={settled ? `${settled.settled}-${board?.id}` : 'r'}
            settledNote={settled?.settled ? `${settled.settled} settled just now` : null} p={p} date={date} stats={cfg.stats} />}
          {tab === 'skipped' && <SkippedTab board={board} />}
        </Card>
      </div>
      )}
    </Shell>
  )
}

function Shell({ children }: { children: React.ReactNode }) {
  return <div className="mx-auto max-w-[1480px] space-y-4 p-4">{children}</div>
}

function Header({ board, loading, onRefresh, date, onDate }: { board: BoardSummary | null; loading: boolean; onRefresh: () => void; date: string; onDate: (d: string) => void }) {
  return (
    <Card className="flex flex-wrap items-center justify-between gap-4 px-6 py-4">
      <div>
        <h1 className="text-xl font-extrabold tracking-tight">Safe Parlay Indicator</h1>
        <p className="text-sm text-mute">NBA player props on Polymarket US · {longDate(date)} · research only · ranks single legs, checks only the combos you pick</p>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {board && Object.entries(board.sources).map(([name, err]) => {
          const partial = name === 'Statz' && !err && Object.keys(board.statz_errors).length > 0
          const unused = name === 'Statz' && !err && board.prop_count === 0
          return (
            <Chip key={name} tone={err ? 'bad' : unused ? 'mute' : partial ? 'warn' : 'good'}
              title={err ?? (partial ? Object.entries(board.statz_errors).map(([what, e]) => `${what}: ${e}\n  → ${board.statz_effects[what]}`).join('\n') : undefined)}>
              {err ? '✗' : unused ? '–' : partial ? '⚠' : '✓'} {name}{partial ? `: ${Object.keys(board.statz_errors).length} failed calls` : unused ? ': not called' : ''}
            </Chip>
          )
        })}
        {board && <span className="text-sm text-mute">refreshed {etTime(board.fetched_at)} ET</span>}
        <input type="date" value={date} onChange={(e) => e.target.value && onDate(e.target.value)}
          className="rounded-control bg-raised px-3 py-2 text-sm [color-scheme:dark]" />
        <Button kind="primary" onClick={onRefresh} busy={loading}>{loading ? 'Refreshing…' : '↻ Refresh'}</Button>
      </div>
    </Card>
  )
}

function Banner({ children, tone }: { children: React.ReactNode; tone: 'bad' | 'warn' }) {
  return <div className={`rounded-panel px-5 py-3 text-sm ${tone === 'bad' ? 'bg-bad-bg text-bad' : 'bg-warn-bg text-warn'}`}>{children}</div>
}
