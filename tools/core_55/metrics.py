"""Reviewer-side joins. Semantic and code correctness votes belong to the independent rubric."""
from statistics import median


def attributable(version, on_input, on_output, off_input, off_output, on_full, off_full):
    """Inputs are the captured host prove messages with their effective journals materialized."""
    if not on_full or off_full or on_output["proof"]["state"] != "proved":
        return False
    if on_input["mode"] != "C" or on_input["reply"] is not None:
        return False
    journal=on_input["journal"]
    expected=dict(on_input,journal=journal+[dict(step="revoke",id=version)])
    if off_input != expected:
        return False
    confirmations=[e for e in journal if e["step"]=="confirm" and e["id"]==version]
    if len(confirmations)!=1:
        return False
    fingerprint=confirmations[0]["fingerprint"]
    def bound(row):
        return any(g.get("from_")=="construction" and g.get("event")==version and
                   g.get("fingerprint")==fingerprint
                   for c in row["reading"]["candidates"] for items in c["grounds"].values() for g in items)
    return bound(on_output) and not bound(off_output)


def episode_metrics(rows):
    if len(rows)!=8 or len({r["episode"] for r in rows})!=8:
        raise ValueError("eight distinct original episodes required")
    versions=[r["version"] for r in rows if r["version"] is not None]
    if len(versions)!=len(set(versions)):
        raise ValueError("one distinct version per accepted episode")
    accepted={r["episode"] for r in rows if r["version"] is not None}
    acquired={r["episode"] for r in rows if r["correct_acquisition"]} & accepted
    original={r["episode"] for r in rows if r["original_full"]}
    transferred=set()
    for r in rows:
        for witness in r["attributed_full_transfers"]:
            if (r["version"] is None or witness["version"]!=r["version"] or
                    not witness["normal"] or not witness["disabled"] or witness["normal"]==witness["disabled"]):
                raise ValueError("unlinked causal witness")
            transferred.add(r["episode"])
    costs=[r["units"] for r in rows]
    if any(type(n) is not int or not 0<=n<=6 for n in costs):
        raise ValueError("turn budget exceeded")
    joint=acquired & original & transferred
    return dict(joint=sorted(joint),unattributed=sorted(accepted-transferred),
                passes_joint_and_attribution=len(joint)>=7 and accepted<=transferred,
                total_units=sum(costs),max_units=max(costs),median_units=median(costs))


def policy_advantage(target_full, fixed_full, target_units, fixed_units):
    return ((target_full-fixed_full>=4 and target_units<=fixed_units) or
            (fixed_units>0 and target_full>=fixed_full and 4*target_units<=3*fixed_units))
