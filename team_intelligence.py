"""Read-only team statistics from verified model match rows."""
def summarize_team(rows, team, limit=20):
    games = sorted([(str(d), h == team, int(hg if h == team else ag), int(ag if h == team else hg)) for d,h,a,hg,ag in rows if team in (h,a)], reverse=True)[:limit]
    def stats(g):
        n=len(g)
        w=sum(x[2]>x[3] for x in g)
        l=sum(x[2]<x[3] for x in g)
        gf=sum(x[2] for x in g)
        ga=sum(x[3] for x in g)
        return dict(matches=n,wins=w,draws=n-w-l,losses=l,goals_for=gf,goals_against=ga,goal_difference=gf-ga,win_rate=w/n if n else None,draw_rate=(n-w-l)/n if n else None,loss_rate=l/n if n else None,goals_per_game=gf/n if n else None,conceded_per_game=ga/n if n else None,clean_sheet_rate=sum(x[3]==0 for x in g)/n if n else None,points_per_game=(3*w+n-w-l)/n if n else None)
    return dict(team=team,overall=stats(games),home=stats([x for x in games if x[1]]),away=stats([x for x in games if not x[1]]),recent=[dict(date=d,home=h,gf=f,ga=a) for d,h,f,a in games],possession=None,pass_accuracy=None,source='model historical match rows',data_end=games[0][0] if games else None)
