"""Application-agnostic routines from explicitly enabled local activity records."""
from collections import defaultdict, Counter
from datetime import timedelta
from statistics import median


def minute(dt):
    return dt.hour * 60 + dt.minute


def distance(a,b):
    return abs((a-b+720)%1440-720)


def learn(events, now, excluded=()):
    # Events are UTC timestamps; evaluate in the computer's current local zone.
    # No content or application-specific assumptions are used.
    excluded=set(excluded)
    today=now.astimezone().date()
    first=defaultdict(dict); transitions=defaultdict(lambda: defaultdict(set)); opportunities=defaultdict(set)
    days=set(); previous=None
    for dt,app in sorted(events):
        local=dt.astimezone(); day=local.date()
        if app in excluded:
            previous=None; continue
        if day>=today or day<today-timedelta(days=30):
            previous=None; continue
        days.add(day)
        first[app].setdefault(day,minute(local))
        if previous:
            pdt,pa=previous
            delta=(dt-pdt).total_seconds()
            if pa!=app and pdt.astimezone().date()==day and 20<=delta<=900:
                transitions[pa][app].add(day)
        opportunities[app].add(day)
        previous=(dt,app)
    routines=[]; lapses=[]; sequences=[]
    for app, entries in first.items():
        # Day type matters: do not assume a weekday routine applies on weekends.
        for weekend in (False,True):
            eligible={d:m for d,m in entries.items() if (d.weekday()>=5)==weekend}
            if len(eligible)<3: continue
            best=[]
            for center in eligible.values():
                cluster=[(d,m) for d,m in eligible.items() if distance(m,center)<=45]
                if len(cluster)>len(best): best=cluster
            if len(best)<3 or len(best)/len(eligible)<.7: continue
            center=best[0][1]
            mid=round(median([center+((m-center+720)%1440-720) for _,m in best]))%1440
            observed=sum((d.weekday()>=5)==weekend for d in days if d>=min(eligible))
            if observed and len(best)/observed>=.6:
                routines.append((app,mid,len(best),weekend))
        dates=sorted(entries)
        if len(dates)>=4:
            gaps=[(b-a).days for a,b in zip(dates,dates[1:])]
            typical=median(gaps); age=(today-dates[-1]).days
            since=sum(d>dates[-1] for d in days)
            if typical<=4 and age>=max(4,2.5*typical) and since>=3:
                lapses.append((app,age,len(dates)))
    for a,targets in transitions.items():
        for b,ds in targets.items():
            n=len(ds); total=len(opportunities[a])
            if n>=3 and n/total>=.7:
                sequences.append((a,b,n,total))
    return {'routines':sorted(routines,key=lambda r:-r[2]),'sequences':sorted(sequences,key=lambda r:-r[2]),'lapses':sorted(lapses,key=lambda r:-r[2])}
