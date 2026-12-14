"""Pure continuation. The caller retains the latest pin separately per episode."""
from cognitive_core import digest


def run(request, assess):
    if "origin" in request:
        origin, history = request["origin"], []
    else:
        saved = request["saved"]
        if digest(saved)!=request["pin"] or request["context"]!=saved["origin"]["context"]:
            return {"error":"stale"}
        origin, history = saved["origin"], saved["history"].copy()
    while True:
        current = assess(origin,history)
        if "question" in current:
            if len(history)>=origin["limit"]:
                current["deferred"] = current.pop("question")
                current["state"] = "budget"
            else:
                q = current["question"]
                q["ticket"] = digest([origin,history,q])
        if "origin" in request or "reply" not in request:
            break
        if current!=saved["current"] or "question" not in current or (
                request.get("ticket")!=current["question"]["ticket"]):
            return {"error":"stale"}
        history.append(dict(before=current,reply=request["reply"]))
        request = {}
    saved = dict(origin=origin,history=history,current=current)
    return dict(saved=saved,pin=digest(saved))
