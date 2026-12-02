"""V7.7 experimental player impact model. Not fitted to historical lineup outcomes."""
from statistics import median
import numpy as np

VERSION = 'player-impact-v1-experimental'
POSITION_WEIGHTS = {'attack': (1., 0.), 'mid': (.65, .35), 'def': (0., 1.), 'gk': (0., 1.)}
MAX_EFFECT = .45
MIN_MINUTES = 270
SHRINK_MINUTES = 450


def estimate(player, squad, absent_names):
    """Return a data-backed heuristic or an explicit manual fallback.
    Same-position available teammates are proxies, not known starters/replacements.
    The snapshot is server validated and date-filtered by squad_view.
    """
    base = {'name': player.name, 'side': player.side, 'position': player.position,
            'absence_fraction': player.availability, 'manual_weight': player.importance,
            'requested_mode': player.impact_mode, 'source': None, 'minutes': None,
            'goal_contributions_per_90': None, 'peer_count': 0,
            'replacement_proxy_per90': None, 'minutes_share_proxy': None}
    weight = player.importance
    mode, reason = 'manual', 'manual_selected'
    if player.impact_mode == 'auto':
        snap = (squad or {}).get('snapshot') or {}
        players = (squad or {}).get('players') or []
        target = next((p for p in players if p['name'].casefold() == player.name.casefold()), None)
        if not snap or not snap.get('stats_scope') or snap.get('stale'):
            reason = 'no_fresh_scoped_statistics'
        elif not target or target['position'] != player.position:
            reason = 'player_or_position_not_verified'
        elif target.get('minutes') is None or target['minutes'] < MIN_MINUTES:
            reason = 'insufficient_minutes'
        else:
            peers = [p for p in players if p['position'] == player.position
                     and p['name'].casefold() != player.name.casefold()
                     and p['name'].casefold() not in absent_names
                     and p.get('minutes') is not None and p['minutes'] >= MIN_MINUTES]
            if not peers:
                reason = 'no_available_position_peers'
            else:
                exposure = min(1., target['minutes'] / max([target['minutes'], *[p['minutes'] for p in peers]]))
                base.update(source=snap, minutes=target['minutes'], peer_count=len(peers),
                            minutes_share_proxy=exposure)
                # Exposure is only a proxy for reliance, not defensive performance.
                weight = .02 + .08 * exposure
                mode, reason = 'minutes_proxy', 'minutes_only_not_skill'
                if player.position in ('attack', 'mid'):
                    valid = [p for p in peers if p.get('goals') is not None and p.get('assists') is not None]
                    if target.get('goals') is not None and target.get('assists') is not None and valid:
                        rate = 90 * (target['goals'] + target['assists']) / target['minutes']
                        prior = median(90*(p['goals']+p['assists'])/p['minutes'] for p in valid)
                        # Shrink noisy output rates toward same-position peer median.
                        adjusted = (rate*target['minutes']+prior*SHRINK_MINUTES)/(target['minutes']+SHRINK_MINUTES)
                        gap = max(0., min(1., adjusted-prior))
                        weight += .08 * gap
                        mode, reason = 'attack_proxy', 'minutes_and_shrunk_goal_contributions'
                        base.update(goal_contributions_per_90=rate, replacement_proxy_per90=prior,
                                    peer_count=len(valid))
    weight = min(.18, max(0., weight))
    attack, defence = POSITION_WEIGHTS[player.position]
    effective = weight * player.availability
    return {**base, 'mode': mode, 'reason': reason, 'weight': weight,
            'attack_penalty': effective*attack, 'defence_penalty': effective*defence}


def impact_report(absences, squads):
    absent = {'home': set(), 'away': set()}
    seen = set()
    for p in absences:
        key = p.name.casefold()
        if (p.side, key) in seen:
            raise ValueError('duplicate absence')
        seen.add((p.side, key))
        # A zero-absence entry is not unavailable for peer estimation.
        if p.availability > 0:
            absent[p.side].add(key)
    rows = [estimate(p, squads.get(p.side), absent[p.side]) for p in absences]
    effects = {side: {k: min(MAX_EFFECT, sum(r[k+'_penalty'] for r in rows if r['side']==side))
                     for k in ('attack','defence')} for side in ('home','away')}
    h, a = effects['home'], effects['away']
    log_factors = [a['defence']-h['attack'], h['defence']-a['attack']]
    return {'version': VERSION, 'calibrated': False, 'players': rows, 'effects': effects,
            'goal_log_tilt': log_factors, 'cap': MAX_EFFECT,
            'method': 'score_distribution_exponential_tilt',
            'note': '實驗性情境估計；分鐘與進球助攻為代理指標，未經傷停歷史回測校準；防守及門將缺乏專項表現資料。'}


def tilt(distribution, log_factors):
    """Reweight the full native score matrix; never reconstruct as Poisson."""
    if not any(log_factors):
        return distribution.copy()
    h, a = np.indices(distribution.shape)
    exponent = log_factors[0]*h + log_factors[1]*a
    weighted = distribution * np.exp(exponent - exponent.max())
    return weighted / weighted.sum()


def adjust_models(distributions, report):
    factors = report['goal_log_tilt']
    result = {name: tilt(p, factors) for name,p in distributions.items() if name != 'Ensemble'}
    # Preserve the existing equal-weight mixture architecture.
    if 'Ensemble' in distributions:
        result['Ensemble'] = (np.mean(list(result.values()), axis=0) if any(factors)
                              else distributions['Ensemble'].copy())
    return result
