"""Inert wire schema, usable by the host before forwarding any user-provided data."""


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def fields(obj, *names):
    require(isinstance(obj,dict) and set(obj)==set(names),"unexpected_fields")


def text(value, limit):
    require(isinstance(value,str) and 0<len(value)<=limit,"invalid_text")


def optional_id(value):
    if value is not None:
        text(value,128)


def subject_events(events):
    require(isinstance(events,list),"invalid_subject_journal")
    for event in events:
        text(event["id"],128)
        step=event["step"]
        if step=="ask":
            fields(event,"step","id")
        elif step=="confirm":
            fields(event,"step","id","replaces")
            optional_id(event["replaces"])
        else:
            require(step=="explain","unknown_subject_event")
            fields(event,"step","id","entry")
            entry=event["entry"]
            require(entry["head"] in ("entity","domain"),"unknown_head")
            required={"head","scope","forms","explanation" if entry["head"]=="entity" else "value"}
            require(required<=set(entry)<=required|{"explanation","value"},"invalid_subject_fields")
            for key in ("explanation","value"):
                if key in entry:
                    text(entry[key],512)
            for key in ("scope","forms"):
                require(isinstance(entry[key],list) and entry[key],"invalid_subject_terms")
                for word in entry[key]:
                    text(word,256)


def demo_shape(demo):
    fields(demo,"question","span","events","explanation")
    text(demo["question"],512)
    text(demo["explanation"],128)
    span=demo["span"]
    require(isinstance(span,list) and len(span)==2 and all(type(n) is int for n in span) and
            0<=span[0]<span[1]<=len(demo["question"]),"invalid_span")
    subject_events(demo["events"])


def journal_shape(journal):
    require(isinstance(journal,list),"invalid_journal")
    for event in journal:
        text(event["id"],128)
        if event["step"]=="propose":
            fields(event,"step","id","scope","examples","counterexample")
            text(event["scope"],128)
            require(isinstance(event["examples"],list) and len(event["examples"])==2,"two_examples_required")
            for demo in [*event["examples"],event["counterexample"]]:
                demo_shape(demo)
        elif event["step"]=="confirm":
            fields(event,"step","id","fingerprint","replaces")
            text(event["fingerprint"],64)
            optional_id(event["replaces"])
        else:
            require(event["step"]=="revoke","unknown_event")
            fields(event,"step","id")


def teacher_shape(answer):
    action=answer["action"]
    shapes={"explain":("explanation","scope"),"positive":("demo",),"negative":("demo",),
            "confirm":("fingerprint","token"),"amend":("scope","replaces"),"clarify":("value",),"decline":()}
    require(isinstance(action,str) and action in shapes,"unknown_answer")
    fields(answer,"action","ticket",*shapes[action])
    for key in shapes[action]:
        if key=="demo":
            demo_shape(answer[key])
        elif key=="replaces":
            optional_id(answer[key])
        else:
            text(answer[key],128)
