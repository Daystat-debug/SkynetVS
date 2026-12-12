"""One local UI. A preview is never interpreted as an owner response."""
import json
import tkinter as tk
from tkinter import ttk, messagebox


def show(app,smoke=False):
    ui = tk.Tk()
    if smoke:
        ui.withdraw()
    ui.title("SkynetVS  /  Лаборатория")
    ui.geometry("920x665")
    ui.minsize(820,620)
    bg,ink,muted,accent = "#101923","#eff4f7","#afc2d0","#68dfbf"
    ui.configure(bg=bg)
    style = ttk.Style(ui)
    style.theme_use("clam")
    style.configure(".",font=("Segoe UI",10),background=bg,foreground=ink)
    style.configure("TButton",background="#20384a",borderwidth=0,padding=(11,8))
    style.map("TButton",background=[("active","#315169")])
    style.configure("Send.TButton",background=accent,foreground=bg)
    style.map("Send.TButton",background=[("active","#94fada")])
    style.configure("TEntry",fieldbackground="white",foreground=bg,padding=7)
    style.configure("TCombobox",foreground=bg)
    style.map("TCombobox",fieldbackground=[("readonly","white")],foreground=[("readonly",bg)])
    frame = ttk.Frame(ui,padding=20)
    frame.pack(fill="both",expand=True)
    frame.columnconfigure(0,weight=1)
    frame.rowconfigure(2,weight=1)
    ttk.Label(frame,text="SkynetVS    /    Локальный стенд",font=("Segoe UI Semibold",20)).grid(sticky="w")
    ttk.Label(frame,text="Изолированный профиль на D:   ·   Сеть и микрофон выключены   ·   Окна и медиа — модель",
              foreground=muted).grid(sticky="w",pady=(4,14))
    body = ttk.Frame(frame)
    body.grid(sticky="nsew")
    body.columnconfigure(0,weight=1)
    body.rowconfigure(0,weight=1)
    log = tk.Text(body,bg="#192939",fg=ink,font=("Segoe UI",11),wrap="word",width=42,
                  relief="flat",padx=16,pady=14,state="disabled")
    log.grid(sticky="nsew",padx=(0,16))
    log.tag_configure("user",foreground=accent)
    panel = ttk.Frame(body)
    panel.grid(row=0,column=1,sticky="nsew")
    brief = ttk.Label(panel,width=37,wraplength=275,foreground=accent)
    brief.pack(anchor="w",pady=(0,8))
    def say(text,who="answer"):
        log.configure(state="normal")
        log.insert("end",str(text)+"\n\n",who)
        log.see("end")
        log.configure(state="disabled")
    context = tk.StringVar(value="home")
    kind = tk.StringVar(value="alias")
    def select(var,items):
        field = ttk.Combobox(panel,textvariable=var,values=items,state="readonly")
        field.pack(fill="x",pady=3)
        return field
    ttk.Label(panel,text="Контекст и тип привязки").pack(anchor="w")
    select(context,("home","work")).bind("<<ComboboxSelected>>",
        lambda e: app.invoke("context",context.get()))
    select(kind,("alias","duration"))
    entries = []
    for title in ("Имя одним словом","ID приложения или секунды"):
        ttk.Label(panel,text=title).pack(anchor="w")
        box = ttk.Entry(panel)
        box.pack(fill="x",pady=2)
        entries.append(box)
    facts = tk.Listbox(panel,height=4,width=35,bg="#192939",fg=ink,relief="flat",
                       selectbackground="#38665d",exportselection=False)
    ids = []
    def refresh():
        facts.delete(0,"end")
        ids.clear()
        for f in app.host.memory.records():
            ids.append(f["id"])
            facts.insert("end",f["context"]+" · "+f["name"]+" → "+f["value"])
    def handle(result):
        while result.get("status")=="ASK":
            if result["code"] in ("ask_unit","ask_duration"):
                say(result["message"])
                return
            if not messagebox.askyesno("Решение владельца",result["message"]+"\n"+str(result["preview"]),parent=ui):
                app.invoke("cancel")
                say("Отменено.")
                return
            result = app.invoke("approve",result["nonce"])
        say(result["message"])
        refresh()
    def teach():
        try:
            handle(app.invoke("teach",kind.get(),*(e.get().strip() for e in entries)))
        except ValueError:
            say("Проверьте имя и значение. ID — notepad, calc, editor, browser. Длительность — 1–86400 с.")
    ttk.Button(panel,text="Проверить и запомнить",command=teach).pack(fill="x",pady=6)
    facts.pack(fill="x")
    def remove():
        ix = facts.curselection()
        if ix and messagebox.askyesno("Отзыв","Отозвать и удалить выбранную привязку?",parent=ui):
            app.invoke("erase",ids[ix[0]])
            refresh()
    ttk.Button(panel,text="Отозвать и удалить",command=remove).pack(fill="x",pady=4)
    bar = ttk.Frame(frame)
    bar.grid(sticky="ew",pady=(14,0))
    field = ttk.Entry(bar,font=("Segoe UI",12))
    field.pack(side="left",expand=True,fill="x",padx=(0,8))
    def submit(*_):
        text = field.get().strip()
        if not text:
            return
        field.delete(0,"end")
        say(text,"user")
        p = app.host.pending
        reply = p[0] if p and p[2] in ("ask_unit","ask_duration") else ""
        handle(app.invoke("text",text,reply))
    field.bind("<Return>",submit)
    ttk.Button(bar,text="Отправить",style="Send.TButton",command=submit).pack(side="left")
    ttk.Button(bar,text="Сбросить вопрос",command=lambda:app.invoke("cancel")).pack(side="left",padx=(8,0))
    shown = set()
    def poll():
        snapshot = app.invoke("inspect")
        state = snapshot["workspace"][2]
        sec = app.host.read("TIMER_STATUS")["value"]
        brief.configure(text=f"Таймер   {sec} с     ·     Уровень   {state['level']}\n"
                        +"Окна   "+(", ".join(state["windows"]) or "—")+"\n"
                        +("Диктовка в черновик" if state["dictation"] else "Режим команд"))
        for uid,body in snapshot["alerts"]:
            if uid not in shown:
                shown.add(uid)
                say("Уведомление · "+body)
        ui.after(700,poll)
    def acknowledge():
        for uid,_ in app.host.world.alerts():
            if uid in shown:
                app.invoke("ack",uid)
    ttk.Button(panel,text="Подтвердить уведомления",command=acknowledge).pack(fill="x")
    def inspect():
        dialog = tk.Toplevel(ui)
        dialog.title("SkynetVS  /  Черновик, привязки и состояние")
        view = tk.Text(dialog,bg=bg,fg=ink,font=("Consolas",11),wrap="word",padx=14,pady=14)
        view.pack(fill="both",expand=True)
        data = app.invoke("inspect")
        view.insert("end","Черновик\n"+data["workspace"][2]["draft"]+"\n\n"
                    +json.dumps(data,ensure_ascii=False,indent=2))
        view.configure(state="disabled")
    ttk.Button(panel,text="Черновик и состояние",command=inspect).pack(fill="x",pady=4)
    refresh()
    say("Поставь таймер на пять   ·   Открой блокнот\nНапомни через 1 минуту проверить чай\n"
        "Для личных имён — «открой моё приложение заметки» или «поставь таймер режим чай». "
        "Сначала создайте привязку справа.")
    poll()
    if smoke:
        ui.update_idletasks()
        ui.destroy()
    else:
        field.focus_set()
        ui.mainloop()
