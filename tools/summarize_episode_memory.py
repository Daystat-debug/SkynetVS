"""Summarize the frozen individual grades, without running the planner or reading the rubric."""
from collections import defaultdict
import json
from pathlib import Path
from statistics import median

DIR = Path(__file__).resolve().parents[1]/"docs/maintenance/core_22"
ARMS = ("none","exact","terms")


def summarize(rows, times, arm):
    stats = {}
    for phase in ("auto","final"):
        grades = [r[arm][phase] for r in rows]
        stats[phase] = dict(facts=sum(len(g["facts"]) for g in grades),
                            full=sum(g["full"] for g in grades),partial=sum(g["partial"] for g in grades),
                            false_full=sum(g["false_full"] for g in grades),
                            wrong=sum(len(g["wrong"]) for g in grades),wrong_kind=sum(len(g["wrong_kind"]) for g in grades))
    states = [r[arm] for r in rows]
    return dict(**stats,asked=sum(s["asked"] for s in states),
                averted_correct=sum(r["none"]["asked"] and not r[arm]["asked"] and r[arm]["auto"]["full"] for r in rows),
                avoidable=sum(r[arm]["asked"] and any(r[a]["auto"]["full"] for a in ARMS) for r in rows),
                no_gain=sum(s["asked"] and s["auto"]["facts"]==s["final"]["facts"] for s in states),
                attempted=sum(s["memory_attempt"] for s in states),
                auto_steps=sum(s["auto_steps"] for s in states),total_steps=sum(s["total_steps"] for s in states),
                median_ms=[round(median(times[r["id"]][arm][i] for r in rows)) for i in (0,1)])


if __name__=="__main__":
    rows = json.loads((DIR/"scores.json").read_bytes())
    times = json.loads((DIR/"latency.json").read_bytes())
    for arm in ARMS:
        print(arm,json.dumps(summarize(rows,times,arm)))
    groups = defaultdict(list)
    for row in rows:
        groups[row["group"]].append(row)
    for group,items in groups.items():
        print(group,len(items),*[sum(len(r[a]["auto"]["facts"]) for r in items) for a in ARMS])
