// One flag icon per leg and the plain-language explanation of each flag, built only from fields the
// API already sends (flags are computed in spi.filters; this only words them). Ported from the NFL tool.
import type { Leg, Params } from './api'

export type FlagLevel = 'red' | 'orange' | 'yellow' | 'watch' | 'grey'

const STAT_WORD: Record<string, string> = { PTS: 'points', REB: 'rebounds', AST: 'assists', '3PM': 'threes' }

/** Icon colour: injury (red) > projection / thin cushion (orange) > minutes / bench / matchup (yellow)
 *  > watchlist (accent) > anything else set or not computable (grey). null = no flags at all. */
export function flagLevel(l: Leg): FlagLevel | null {
  if (l.flag_injury) return 'red'
  if (l.flag_projection || l.flag_cushion) return 'orange'
  if (l.flag_minutes || l.flag_bench || l.flag_matchup) return 'yellow'
  if (l.flag_watch) return 'watch'
  const off = l.slate_unpublished ?? []
  const others = [l.flag_b2b, l.flag_blowout, l.team_mismatch].some(Boolean)
    || [l.flag_injury, l.flag_cushion, l.flag_minutes, l.flag_bench, l.flag_matchup, l.flag_b2b].some((f) => f === null)
    || (l.flag_projection === null && !off.includes('projection')) || (l.flag_blowout === null && !off.includes('blowout'))
  return others ? 'grey' : null
}

const ord = (n: number) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] ?? 'th'}`
const list = (xs: string[]) => (xs.length > 1 ? `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}` : xs[0])

export type Explanation = { label: string; text: string; tone: FlagLevel }

/** One entry per flag that is on or can't be computed, in icon-priority order. */
export function flagExplanations(l: Leg, p: Params): Explanation[] {
  const out: Explanation[] = []
  const off = l.slate_unpublished ?? []  // slate-wide gaps are said once in the header, not per leg
  const add = (tone: FlagLevel, label: string, text: string) => out.push({ tone, label, text })

  if (l.flag_injury) {
    const own = l.injury !== 'Healthy' && p.inj.includes(l.injury)
    const mates = l.teammates_out ?? []
    if (own) add('red', 'Injury', `He is listed ${l.injury} on the injury report${l.injury_note ? `: ${l.injury_note}` : '.'}`)
    if (mates.length) add('red', 'Teammate out', `His team's top-2 scorer${mates.length > 1 ? 's' : ''} ${list(mates)} ${mates.length > 1 ? 'are' : 'is'} listed Out: his role and shots may change.`)
  } else if (l.flag_injury === null && l.injury !== 'Unknown') {
    add('grey', 'Injury?', `His own status is clear, but the team's top scorers or injury report didn't load, so the teammate check can't run.`)
  }
  if (l.injury === 'Unknown') add('grey', 'Injury status unknown', `${l.team}'s injury report didn't load from Statz this refresh, so his status isn't known. Not shown as Healthy; the injury filter hides him.`)
  if (l.flag_projection) add('orange', 'Projection below the line', `Statz projects ${l.projection?.toFixed(1)} ${l.stat}; the filter wants at least ${l.line} + ${p.proj_margin} = ${l.line + p.proj_margin}.`)
  else if (l.flag_projection === null && !off.includes('projection')) add('grey', 'Projection?', `Statz hasn't published a ${l.stat} projection for him on this slate, or ${l.team}'s projections didn't load (the Statz badge would list that), so this check can't run.`)
  if (l.flag_cushion) add('orange', 'Thin cushion', `He averages ${l.avg_stat?.toFixed(1)} ${l.stat} over his last ${l.games} games, within ${Math.round(p.cushion * 100)}% of the line ${l.line} (or below it).`)
  else if (l.flag_cushion === null) add('grey', 'Thin cushion?', `No played games in his log, so this check can't run.`)
  if (l.flag_matchup) add('yellow', 'Tough matchup', `${l.opponent} allows the ${ord(l.opp_def_rank ?? 0)}-fewest points per game in the league (Statz).`)
  else if (l.flag_matchup === null) add('grey', 'Tough matchup?', `Statz's points-allowed ranking didn't load (or has no ${l.opponent}), so this check can't run.`)
  if (l.flag_minutes) add('yellow', 'Unstable minutes', `His last 5 games' minutes fell below ${p.mins_ratio}× his window average, or swing by more than ${p.mins_std} min.`)
  else if (l.flag_minutes === null) add('grey', 'Minutes?', `No minutes in his log, so this check can't run.`)
  if (l.flag_bench) add('yellow', 'Bench (low minutes)', `He averages ${l.avg_minutes?.toFixed(1)} min over his last ${l.games} games, under ${p.bench_min}.`)
  else if (l.flag_bench === null) add('grey', 'Bench?', `No played games in his log, so this check can't run.`)
  if (l.flag_watch) add('watch', 'Watchlist', l.watch_reason ?? 'On your watchlist.')
  if (l.flag_b2b) add('grey', 'Back-to-back', `His team played yesterday.`)
  else if (l.flag_b2b === null) add('grey', 'Back-to-back?', `Yesterday's schedule didn't load, so this check can't run.`)
  if (l.flag_blowout) add('grey', 'Blowout risk', `One side's Statz win chance is ${p.blowout}% or more: starters may sit late.`)
  else if (l.flag_blowout === null && !off.includes('blowout')) add('grey', 'Blowout?', `Statz hasn't published win probabilities for this game yet, or today's schedule didn't load (the Statz badge would list that), so this check can't run.`)
  if (l.team_mismatch) add('grey', 'Team mismatch', `Polymarket lists him on ${l.team} but Statz has him on ${l.statz_team}: a trade, or a different player with the same name.`)
  return out
}

/** Shown under the Flags card: why REB/AST/3PM legs never get a matchup flag. */
export function matchupNote(l: Leg): string | null {
  return l.stat === 'PTS' ? null : `Tough matchup isn't checked for ${STAT_WORD[l.stat] ?? l.stat}: Statz only ranks teams by points allowed.`
}

export const FLAG_COLOR: Record<FlagLevel, string> = {
  red: 'text-bad', orange: 'text-caution', yellow: 'text-warn', watch: 'text-accent', grey: 'text-mute',
}
