"""Validate authorized squad and fixture-specific availability snapshots."""
from datetime import date
from functools import lru_cache
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, HttpUrl, StringConstraints, model_validator

from history_data import atomic_write, club_key

Position = Literal['attack', 'mid', 'def', 'gk']
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ESPN_CODES = {'EPL': 'eng.1', 'LaLiga': 'esp.1', 'SerieA': 'ita.1', 'Bundesliga': 'ger.1',
              'Ligue1': 'fra.1', 'UCL': 'uefa.champions'}


class Player(BaseModel):
    name: Name
    position: Position
    jersey: int | None = Field(None, ge=0, le=999)
    minutes: int | None = Field(None, ge=0, le=10_000)
    goals: int | None = Field(None, ge=0)
    assists: int | None = Field(None, ge=0)


class Availability(BaseModel):
    name: Name
    position: Position
    status: Literal['injured', 'suspended', 'doubtful']
    fixture_date: date
    reported_on: date
    source_url: HttpUrl

    @model_validator(mode='after')
    def report_precedes_fixture(self):
        if self.reported_on > self.fixture_date:
            raise ValueError('availability report follows fixture date')
        return self


class Squad(BaseModel):
    club: Name
    as_of: date
    source_url: HttpUrl
    provider: Literal['ESPN', 'Wikipedia', 'club', 'league', 'other']
    espn_team_id: Annotated[str, StringConstraints(pattern=r'^\d{1,10}$')] | None = None
    stats_scope: Name | None = None
    players: list[Player] = Field(default_factory=list, max_length=100)
    availability: list[Availability] = Field(default_factory=list, max_length=200)

    @model_validator(mode='after')
    def validate_scope(self):
        if any(p.minutes is not None or p.goals is not None or p.assists is not None for p in self.players) and not self.stats_scope:
            raise ValueError('stats_scope required for player statistics')
        if len({p.name.casefold() for p in self.players}) != len(self.players):
            raise ValueError('duplicate player')
        return self


@lru_cache(maxsize=2)
def load_squads(path: Path, version: int):
    raw = json.loads(path.read_text(encoding='utf-8'))
    squads = [Squad.model_validate(item) for item in raw]
    result = {club_key(s.club): s for s in squads}
    if not all(result) or len(result) != len(squads):
        raise ValueError('duplicate or invalid club')
    return result


def squad_view(squad, league, club, fixture_date, today):
    code = ESPN_CODES[league]
    directory = f'https://www.espn.com/soccer/teams/_/league/{code}'
    espn_url = (f'https://www.espn.com/soccer/team/squad/_/id/{squad.espn_team_id}'
                if squad and squad.espn_team_id else directory)
    out = {'club': club, 'espn_url': espn_url, 'snapshot': None, 'players': [], 'availability': []}
    if squad is None or squad.as_of > min(today, fixture_date):
        return out
    out['snapshot'] = {'as_of': squad.as_of, 'source_url': str(squad.source_url), 'provider': squad.provider,
                       'stats_scope': squad.stats_scope, 'stale': (today-squad.as_of).days > 30}
    for p in squad.players:
        per90 = (90*(p.goals+p.assists)/p.minutes
                 if p.minutes is not None and p.minutes >= 270 and p.goals is not None and p.assists is not None else None)
        out['players'].append({**p.model_dump(), 'goal_contributions_per_90': per90})
    latest = {}
    for item in sorted(squad.availability, key=lambda a: a.reported_on):
        if item.fixture_date == fixture_date and item.reported_on <= today:
            latest[item.name.casefold()] = item
    out['availability'] = [item.model_dump(mode='json') for item in latest.values()]
    return out


def normalize_espn_roster(export, as_of, club=None):
    """Read an authorized local ESPN roster export without a network request."""
    team = export['team']
    team_id = str(team['id'])
    positions = {'G': 'gk', 'D': 'def', 'M': 'mid', 'F': 'attack'}
    players = []
    for section in export['athletes']:
        for entry in section.get('items', [section]):
            athlete = entry.get('athlete', entry)
            position = athlete.get('position') or section.get('position') or {}
            if isinstance(position, dict):
                position = position.get('abbreviation')
            if position not in positions:
                raise ValueError('unknown ESPN roster position')
            players.append(Player(name=athlete.get('displayName') or athlete.get('fullName'), position=positions[position]))
    if not players:
        raise ValueError('empty ESPN roster export')
    return Squad(club=club or team['displayName'], as_of=as_of, provider='ESPN', espn_team_id=team_id,
                 source_url=f'https://www.espn.com/soccer/team/squad/_/id/{team_id}', players=players)


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Validate an authorized squad snapshot or normalize an ESPN export')
    parser.add_argument('file', type=Path)
    parser.add_argument('--espn-as-of', type=date.fromisoformat, help='convert an authorized ESPN export dated YYYY-MM-DD')
    parser.add_argument('--club', help='override the club label to match the trained league')
    parser.add_argument('--output', type=Path, help='merge the converted roster into a squad snapshot file')
    args = parser.parse_args()
    try:
        if args.espn_as_of:
            if not args.output or args.file.resolve() == args.output.resolve():
                raise ValueError('provide a distinct --output file for the converted roster')
            export = json.loads(args.file.read_text(encoding='utf-8-sig'))
            squad = normalize_espn_roster(export, args.espn_as_of, args.club)
            snapshots = load_squads(args.output, args.output.stat().st_mtime_ns) if args.output.exists() else {}
            key = club_key(squad.club)
            if key in snapshots:
                existing = snapshots[key]
                if existing.as_of > squad.as_of:
                    raise ValueError('conversion would replace a newer roster')
                squad.availability = existing.availability
            snapshots[key] = squad
            serializable = [s.model_dump(mode='json', exclude_none=True) for s in snapshots.values()]
            atomic_write(args.output, json.dumps(serializable, ensure_ascii=False, indent=2).encode())
        else:
            snapshots = load_squads(args.file, args.file.stat().st_mtime_ns)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f'{exc}\n')
    print(f'Validated {len(snapshots)} clubs, {sum(len(x.players) for x in snapshots.values())} players')
