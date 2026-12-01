"""Read-only team statistics from verified model match rows."""
def summarize_team(rows, team, limit=20):
    games = sorted([(str(d), h == team, int(hg if h == team else ag), int(ag if h == team else hg)) for d,h,a,hg,ag in rows if team in (h,a)], reverse=True)[:limit]
    def stats(g):
        n=len(g)
        w=sum(x[2]>x[3] for x in g)
        l=sum(x[2]<x[3] for x in g)
        gf=sum(x[2] for x in g)
        ga=sum(x[3] for x in g)
        rate=lambda count: count/n if n else None
        result=dict(matches=n,wins=w,draws=n-w-l,losses=l,goals_for=gf,goals_against=ga,goal_difference=gf-ga,win_rate=rate(w),draw_rate=rate(n-w-l),loss_rate=rate(l),goals_per_game=rate(gf),conceded_per_game=rate(ga),clean_sheet_rate=rate(sum(x[3]==0 for x in g)),points_per_game=rate(3*w+n-w-l))
        counts=dict(btts=sum(x[2]>0 and x[3]>0 for x in g),failed_to_score=sum(x[2]==0 for x in g),scored_first_goal_unknown=0,scored_two_plus=sum(x[2]>=2 for x in g),conceded_two_plus=sum(x[3]>=2 for x in g),won_by_two_plus=sum(x[2]-x[3]>=2 for x in g))
        counts.pop("scored_first_goal_unknown")
        for k in (1,2,3,4):
            counts[f"over_{k}_5"]=sum(x[2]+x[3]>k for x in g)
        for k,v in counts.items():
            result[k]=v
            result[k+"_rate"]=rate(v)
        result["total_goals_per_game"]=rate(gf+ga)
        result["goal_difference_per_game"]=rate(gf-ga)
        result["points"]=3*w+n-w-l
        result["max_goals_for"]=max((x[2] for x in g),default=None)
        result["max_goals_against"]=max((x[3] for x in g),default=None)
        result["goal_distribution"]={str(k):sum(x[2]==k for x in g) for k in range(4)}
        result["goal_distribution"]["4+"]=sum(x[2]>=4 for x in g)
        return result
    form=["W" if f>a else "L" if f<a else "D" for _,_,f,a in games]
    streak=next((i for i,v in enumerate(form) if v!=form[0]),len(form)) if form else 0
    return dict(team=team,overall=stats(games),home=stats([x for x in games if x[1]]),away=stats([x for x in games if not x[1]]),recent=[dict(date=d,home=h,gf=f,ga=a,result=v) for (d,h,f,a),v in zip(games,form)],form=form,streak={"result":form[0] if form else None,"length":streak},recent_5=stats(games[:5]),recent_10=stats(games[:10]),possession=None,pass_accuracy=None,xg=None,xga=None,source='model historical match rows',data_end=games[0][0] if games else None)
