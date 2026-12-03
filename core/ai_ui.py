"""Tk integration; networking never runs on the UI thread."""
import json, sqlite3, threading, queue, time, tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime, timezone, timedelta
import ai_engine as eng
from version import VERSION
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from habits import learn

import theme
from theme import fit_window, BG, CARD, TEXT, MUTED, ACCENT, FONT

def merge_profiles(existing,rows):
    """Apply edited rows; keep profiles of hidden providers unchanged and in order."""
    edited={p['name']:dict(p,enabled=e.get(),model=m.get().strip(),rate_in=float(ri.get()),rate_out=float(ro.get())) for p,e,m,ri,ro in rows}
    return [edited.get(p['name'],dict(p)) for p in existing]

class AIPanel:
    def __init__(self,app,path):
        self.app=app; self.root=app.root; self.store=app.store; self.path=path; self.busy=False; self.q=queue.Queue(); self.win=None; self.last=time.monotonic(); self.last_context=None; self.generation=0
        eng.schema(self.store.db)
        try: self.cfg=eng.validate(json.loads(self.store.get('ai_config',json.dumps(eng.defaults()))))
        except Exception: self.cfg=eng.defaults()
        if eng.migrate(self.cfg): self.store.put('ai_config',json.dumps(self.cfg))
        if self.cfg['auto'] and self.cfg['consent']: self.last=time.monotonic()-self.cfg['interval']*60
        self.root.after(500,self.poll)
        self.root.after(15000,self.auto_tick)
    def config_key(self,provider): return 'ai_secret_'+provider
    def profiles(self): return [p for p in self.cfg['profiles'] if p['enabled'] and p['provider'] in eng.ACTIVE_PROVIDERS and (p['provider']=='ollama' or self.store.get(self.config_key(p['provider'])))]
    def cancel(self): self.generation+=1
    def clear(self):
        self.cancel(); self.last_context=None
        self.store.db.execute('DELETE FROM ai_notes'); self.store.db.commit(); self.reload()
    def snapshot(self):
        learned=learn(self.store.events(datetime.now(timezone.utc)),datetime.now(timezone.utc),self.app.excluded)
        return eng.context(self.store.db,self.app.excluded,learned,self.cfg['language'])
    def auto_tick(self):
        try:
            if not getattr(self,'editing',False) and self.cfg['auto'] and self.cfg['consent'] and self.app.enabled and self.app.suggestions_on and not self.busy and time.monotonic()-self.last>=self.cfg['interval']*60:
                self.last=time.monotonic()
                p=self.snapshot(); d=json.loads(p); signature=json.dumps({k:v for k,v in d.items() if k not in ('local_hour','previous_ai_insights_unverified','feedback_profile_rated_useful_counts')},sort_keys=True)
                if d['last_7_days_app_minutes_and_days'] and signature!=self.last_context:
                    self.last_context=signature; self.start('auto',prompt=p)
        finally: self.root.after(15000,self.auto_tick)
    def start(self,mode,only=None,prompt=None):
        if self.busy or getattr(self,'editing',False): return
        if mode!='test' and (not self.cfg['consent'] or not self.app.enabled):
            if mode!='auto': messagebox.showinfo('JARVIS AI','Enable monitoring and approve sharing activity summaries in AI settings first.',parent=self.win or self.root)
            return
        candidates=[only] if only else eng.route(self.profiles(),mode)
        if not candidates:
            if mode!='auto': messagebox.showinfo('JARVIS AI','Enable at least one model and save its key in AI settings.',parent=self.win or self.root)
            return
        cfg=json.loads(json.dumps(self.cfg)); profiles=[]
        for p in candidates:
            try: key='' if p['provider']=='ollama' else eng.crypt(self.store.get(self.config_key(p['provider'])),True)
            except Exception:
                if mode!='auto': messagebox.showerror('JARVIS AI','Could not read the saved key. Re-enter it in settings.',parent=self.win or self.root)
                continue
            profiles.append((p,key))
        if not profiles: return
        if mode=='compare' and len(profiles)<2:
            messagebox.showinfo('JARVIS AI','Enable at least two models to compare.',parent=self.win or self.root); return
        prompt='Connection test. No personal information. Return JSON with summary "OK".' if mode=='test' else (prompt or self.snapshot())
        self.busy=True; self.last=time.monotonic(); generation=self.generation; self.set_status('AI working...')
        def worker():
            results=[]; errors=[]
            def one(pair):
                p,key=pair
                if generation!=self.generation: return p['name'],None,'Cancelled'
                try:
                    with closing(sqlite3.connect(self.path,timeout=10)) as db:
                        result=eng.run_call(db,p,cfg,key,prompt,mode=='test',lambda:generation!=self.generation)
                    return p['name'],result,None
                except Exception as e: return p['name'],None,str(e)
            try:
                if mode=='compare':
                    # Prefer independent providers; same snapshot, independent responses.
                    first=profiles[0]; other=next((x for x in profiles[1:] if x[0]['provider']!=first[0]['provider']),profiles[1])
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        batch=list(pool.map(one,[first,other]))
                    for n,r,e in batch:
                        if e: errors.append(n+': '+e)
                        else: results.append((n,r))
                else:
                    for pair in profiles:
                        if generation!=self.generation: break
                        n,r,e=one(pair)
                        if e:
                            errors.append(n+': '+e)
                            if 'Daily request limit' in e: break
                        else: results.append((n,r)); break
            except Exception as e: errors.append('Local AI engine: '+type(e).__name__)
            self.q.put((generation,mode,results,errors))
        threading.Thread(target=worker,daemon=True).start()
    def set_status(self,text):
        self.status_text=text
        if self.win and self.win.winfo_exists(): self.status.config(text=text)
    def poll(self):
        try:
            while True:
                gen,mode,results,errors=self.q.get_nowait(); self.busy=False
                if gen!=self.generation:
                    ids=[r[0] for _,r in results if r]
                    self.store.db.executemany('DELETE FROM ai_notes WHERE id=?',[(i,) for i in ids]); self.store.db.commit(); self.set_status('Analysis cancelled; any in-flight request may have been billed.'); self.reload(); continue
                text=('Connected: ' if mode=='test' else 'Completed: ')+', '.join(n for n,_ in results) if results else 'No result.'
                if errors: text+=' | '+'; '.join(errors)
                self.set_status(text); self.reload()
                if mode=='auto' and results and self.app.enabled and self.app.suggestions_on:
                    r=results[0][1]
                    if r and r[2] and time.monotonic()-self.app.last_offer>=1800 and not self.app.store.suggested('ai-auto',datetime.now().date().isoformat()):
                        self.app.store.mark('ai-auto',datetime.now().date().isoformat()); self.app.last_offer=time.monotonic(); self.app.current_key='ai-note:'+str(r[0]); self.app.offer(r[2])
        except queue.Empty: pass
        finally: self.root.after(500,self.poll)
    def rate(self,i,useful):
        self.store.db.execute('UPDATE ai_notes SET rating=? WHERE id=?',(int(useful),i)); self.store.db.commit(); self.reload()
    def reload(self):
        if not self.win or not self.win.winfo_exists(): return
        usd,n=eng.spend(self.store.db); self.cost.config(text=f'Estimated month: ${usd:.4f} / ${self.cfg["budget"]:.2f}   |   UTC requests today: {n}/{self.cfg["daily"]}')
        self.rows=self.store.db.execute('SELECT id,ts,profile,summary,suggestion,evidence,rating FROM ai_notes ORDER BY id DESC LIMIT 100').fetchall()
        sel=self.tree.selection(); self.tree.delete(*self.tree.get_children())
        for i,ts,p,s,sg,e,r in self.rows: self.tree.insert('','end',iid=str(i),values=(ts[:16].replace('T',' '),p,'Useful' if r==1 else 'Not useful' if r==0 else '—'))
        if sel and self.tree.exists(sel[0]): self.tree.selection_set(sel[0]); self.detail()
        elif self.rows: self.tree.selection_set(str(self.rows[0][0])); self.detail()
        else: self.write_detail('No AI insights yet.')
    def write_detail(self,text):
        self.detailbox.config(state='normal'); self.detailbox.delete('1.0','end'); self.detailbox.insert('1.0',text); self.detailbox.config(state='disabled')
    def write_sections(self,title,sections):
        t=self.detailbox; t.config(state='normal'); t.delete('1.0','end')
        t.tag_configure('h',foreground=ACCENT,font=(FONT,9,'bold'),spacing1=10,spacing3=2); t.tag_configure('t',foreground=MUTED)
        t.insert('end',title+'\n','t')
        for head,body in sections: t.insert('end',head+'\n','h'); t.insert('end',body+'\n')
        t.config(state='disabled')
    def detail(self,event=None):
        sel=self.tree.selection()
        if not sel: return
        for i,ts,p,s,sg,e,r in self.rows:
            if str(i)==sel[0]: self.write_sections(p,[('SUMMARY',s),('SUGGESTION',sg or 'None'),('EVIDENCE / MODEL HYPOTHESIS',e)]); break
    def window(self):
        if self.win and self.win.winfo_exists(): self.win.deiconify(); self.win.lift(); return
        w=tk.Toplevel(self.root); self.win=w; w.title('JARVIS / AI Engine '+VERSION); w.configure(bg=BG); fit_window(w,900,640)
        s=theme.scale(w); f=ttk.Frame(w,padding=int(16*s)); f.pack(fill='both',expand=True)
        ttk.Label(f,text='AI Engine',style='Heading.TLabel').pack(anchor='w')
        ttk.Label(f,text='Insights from your activity summaries. Nothing is sent without your consent (Connect AI > Privacy & budget).',style='Muted.TLabel').pack(anchor='w',pady=(2,10))
        bar=ttk.Frame(f); bar.pack(fill='x')
        ttk.Button(bar,text='Analyze now',command=lambda:self.start('manual'),style='Accent.TButton').pack(side='left',padx=(0,6))
        for t,fn in [('Connect AI',self.settings),('Test connection',self.test_window),('Preview shared data',self.preview),('Usage log',self.log)]:
            ttk.Button(bar,text=t,command=fn).pack(side='left',padx=(0,6))
        self.cost=ttk.Label(f,text='',style='Muted.TLabel'); self.cost.pack(anchor='w',pady=(12,0))
        self.status=ttk.Label(f,text=getattr(self,'status_text',None) or ('Ready · '+self.profiles()[0]['name'] if self.profiles() else 'Not connected yet. Click Connect AI.'),style='Accent.TLabel',wraplength=int(820*s),justify='left'); self.status.pack(anchor='w',pady=(4,8))
        ttk.Label(f,text='INSIGHTS',style='Section.TLabel').pack(anchor='w',pady=(4,4))
        self.tree=ttk.Treeview(f,columns=('time','model','feedback'),show='headings',height=6)
        for col,txt,width in [('time','Time (UTC)',150),('model','Model',200),('feedback','Feedback',120)]: self.tree.heading(col,text=txt); self.tree.column(col,width=int(width*s))
        self.tree.pack(fill='x'); self.tree.bind('<<TreeviewSelect>>',self.detail)
        b=ttk.Frame(f); b.pack(fill='x',side='bottom',pady=(10,0))
        box,self.detailbox=theme.text_box(f); box.pack(fill='both',expand=True,pady=(8,0))
        def rating(v):
            sel=self.tree.selection()
            if sel: self.rate(int(sel[0]),v)
        ttk.Button(b,text='Useful',command=lambda:rating(True)).pack(side='left',padx=(0,6)); ttk.Button(b,text='Not useful',command=lambda:rating(False)).pack(side='left')
        ttk.Button(b,text='Clear AI insights',style='Danger.TButton',command=lambda:self.clear() if messagebox.askyesno('Clear?','Clear AI insights? Usage ledger is retained for budget safety.',parent=w) else None).pack(side='right')
        self.reload()
    def preview(self):
        self.text_window('Data preview (no network request)',eng.SYSTEM+'\n\n'+json.dumps(json.loads(self.snapshot()),ensure_ascii=False,indent=2))
    def log(self):
        rows=self.store.db.execute('SELECT ts,profile,status,cost,input_tokens,output_tokens FROM ai_calls ORDER BY id DESC LIMIT 200').fetchall()
        self.text_window('Usage log', '\n'.join(f'{t[:19]} | {p} | {s} | ${c:.5f} | {i or 0}/{o or 0} tokens' for t,p,s,c,i,o in rows) or 'No requests yet.')
    def text_window(self,title,text):
        p=tk.Toplevel(self.win or self.root); p.title(title); p.configure(bg=BG); fit_window(p,720,500)
        f=ttk.Frame(p,padding=12); f.pack(fill='both',expand=True)
        box,t=theme.text_box(f); box.pack(fill='both',expand=True); t.insert('1.0',text); t.config(state='disabled')
    def settings(self):
        existing=getattr(self,'settings_win',None)
        if existing is not None and existing.winfo_exists():
            existing.deiconify(); existing.lift(); existing.focus_force(); return
        if self.busy: messagebox.showinfo('AI settings','An analysis is running. Wait for it to finish.',parent=self.win); return
        w=tk.Toplevel(self.win or self.root); self.settings_win=w; w.title('JARVIS / Connect AI — '+VERSION); w.configure(bg=BG); fit_window(w,690,520)
        # Standard Tk/ttk controls; no modal grab, canvas or custom input focus handling.
        self.editing=True; cfg=self.cfg
        def close():
            self.editing=False; self.settings_win=None; w.destroy()
        def destroyed(event):
            if event.widget==w: self.editing=False; self.settings_win=None
        w.bind('<Destroy>',destroyed); w.protocol('WM_DELETE_WINDOW',close)
        self.app.dismiss_popup()
        outer=ttk.Frame(w,padding=16); outer.pack(fill='both',expand=True)
        ttk.Label(outer,text='Connect your AI',style='Heading.TLabel').pack(anchor='w')
        ttk.Label(outer,text='Paste your API key (Paste key button, right-click > Paste, or Ctrl+V), select a model and save.',style='Muted.TLabel').pack(anchor='w',pady=(2,8))
        footer=ttk.Frame(outer); footer.pack(side='bottom',fill='x',pady=(10,0))
        book=ttk.Notebook(outer); book.pack(fill='both',expand=True)
        rows=[]; kv={}; deletes={}; tabs={}; entries={}; checkbuttons={}; pastebuttons={}; model_vars={}
        providers=[(p,t) for p,t in [('anthropic','Claude'),('openai','OpenAI'),('gemini','Gemini'),('ollama','Ollama')] if p in eng.ACTIVE_PROVIDERS]
        for provider,title in providers:
            tab=ttk.Frame(book,padding=12); book.add(tab,text=title); tabs[provider]=tab
            if provider!='ollama':
                saved=bool(self.store.get(self.config_key(provider)))
                ttk.Label(tab,text='API key — '+('saved (leave blank to keep)' if saved else 'not configured')).pack(anchor='w')
                var=tk.StringVar(master=w); delete=tk.BooleanVar(master=w); kv[provider]=var; deletes[provider]=delete
                line=ttk.Frame(tab); line.pack(fill='x',pady=(4,4))
                entry=ttk.Entry(line,textvariable=var,show='*'); entry.pack(side='left',fill='x',expand=True); entries[provider]=entry
                def paste(v=var,d=delete,ent=entry,provider=provider):
                    try: value=w.clipboard_get().strip()
                    except tk.TclError: messagebox.showinfo('Paste API key','Copy your API key first.',parent=w); return
                    if not value: return
                    v.set(value); d.set(False); ent.focus_set(); ent.icursor('end')
                    # A newly entered key activates the first model if none were selected.
                    active=model_vars[provider]
                    if not any(x.get() for x in active): active[0].set(True)
                pastebuttons[provider]=ttk.Button(line,text='Paste key',command=paste); pastebuttons[provider].pack(side='left',padx=(6,0))
                flag=tk.BooleanVar(master=w)
                def show_key(ent=entry,flag=flag):
                    ent.configure(show='' if flag.get() else '*')
                ttk.Checkbutton(tab,text='Show key',variable=flag,command=show_key).pack(anchor='w')
                ttk.Checkbutton(tab,text='Delete saved key on save',variable=delete).pack(anchor='w')
            else: ttk.Label(tab,text='Local Ollama — no API key. Install and download a local model first.').pack(anchor='w')
            ttk.Separator(tab).pack(fill='x',pady=7)
            ttk.Label(tab,text='Select models to enable (multiple allowed):').pack(anchor='w')
            model_vars[provider]=[]
            for p in (p for p in cfg['profiles'] if p['provider']==provider):
                e=tk.BooleanVar(master=w,value=p['enabled']); m=tk.StringVar(master=w,value=p['model']); ri=tk.StringVar(master=w,value=str(p['rate_in'])); ro=tk.StringVar(master=w,value=str(p['rate_out']))
                row=ttk.Frame(tab); row.pack(fill='x',pady=3)
                check=ttk.Checkbutton(row,text=p['name'],variable=e); check.pack(side='left'); checkbuttons[p['name']]=check; model_vars[provider].append(e)
                ttk.Entry(row,textvariable=m,width=25).pack(side='right',fill='x',expand=True,padx=(8,0))
                rows.append((p,e,m,ri,ro))
            ttk.Label(tab,text='Model IDs are editable. Enable only models you can access.').pack(anchor='w',pady=(3,0))
        general=ttk.Frame(book,padding=12); book.add(general,text='Privacy & budget')
        consent=tk.BooleanVar(master=w,value=cfg['consent']); auto=tk.BooleanVar(master=w,value=cfg['auto'])
        ttk.Checkbutton(general,text='Allow selected providers to receive activity summaries and AI insights',variable=consent).pack(anchor='w',pady=4)
        ttk.Checkbutton(general,text='Automatic analysis while monitoring is enabled',variable=auto).pack(anchor='w',pady=4)
        budget=tk.StringVar(master=w,value=str(cfg['budget'])); daily=tk.StringVar(master=w,value=str(cfg['daily'])); interval=tk.StringVar(master=w,value=str(cfg['interval'])); lang=tk.StringVar(master=w,value=cfg['language'])
        b=ttk.Frame(general); b.pack(anchor='w',pady=6)
        for i,(label,var) in enumerate([('Monthly budget ($)',budget),('Daily calls',daily),('Minutes',interval),('Language',lang)]):
            ttk.Label(b,text=label).grid(row=i,column=0,sticky='w',pady=2,padx=(0,8)); ttk.Entry(b,textvariable=var,width=14).grid(row=i,column=1,sticky='w')
        ttk.Label(general,text='Local estimated limits, not a provider billing guarantee.\nConnection tests may cost money but send no activity history.',wraplength=470).pack(anchor='w',pady=3)
        rates=ttk.Frame(book,padding=10); book.add(rates,text='Rates')
        ttk.Label(rates,text='Estimated dollars per million tokens (edit to match provider rates)').pack(anchor='w',pady=(0,5))
        grid=ttk.Frame(rates); grid.pack(anchor='w')
        for j,t in enumerate(('Model','Input $/M','Output $/M')): ttk.Label(grid,text=t).grid(row=0,column=j,sticky='w',padx=4)
        for i,(p,e,m,ri,ro) in enumerate(rows,1):
            ttk.Label(grid,text=p['name']).grid(row=i,column=0,sticky='w',padx=4,pady=3)
            for j,v in [(1,ri),(2,ro)]: ttk.Entry(grid,textvariable=v,width=10).grid(row=i,column=j,padx=4,pady=3)
        def save(test=False):
            try:
                new={'consent':consent.get(),'auto':auto.get() and consent.get(),'budget':float(budget.get()),'daily':int(daily.get()),'interval':int(interval.get()),'language':lang.get().strip()[:24] or 'Hebrew','profiles':merge_profiles(cfg['profiles'],rows)}
                eng.validate(new); protected={}
                for p,v in kv.items():
                    if deletes[p].get(): protected[p]=''
                    elif v.get().strip(): protected[p]=eng.crypt(v.get().strip())
                # Commit config and keys together; never write plaintext keys.
                with self.store.db:
                    for k,v in [(self.config_key(p),v) for p,v in protected.items()]+[('ai_config',json.dumps(new))]:
                        self.store.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(k,v))
                selected=next((p for p,t in tabs.items() if str(t)==book.select()),None)
                self.cfg=new; self.cancel(); self.last_context=None; self.last=time.monotonic(); self.set_status('Settings saved.'); close(); self.reload()
                if test:
                    profiles=[p for p in self.profiles() if p['provider']==selected]
                    if profiles: self.start('test',only=profiles[0])
                    else: self.test_window()
            except Exception as e: messagebox.showerror('AI settings',str(e),parent=w)
        ttk.Button(footer,text='Save settings',command=save,style='Accent.TButton').pack(side='left',padx=(0,6))
        ttk.Button(footer,text='Save & test selected provider',command=lambda:save(True)).pack(side='left')
        ttk.Button(footer,text='Cancel',command=close).pack(side='right')
        w.update_idletasks(); w.deiconify(); w.lift(); w.focus_force(); entries['anthropic'].focus_set()
    def test_window(self):
        if self.busy: return
        p=tk.Toplevel(self.win or self.root); p.title('Test connection'); p.configure(bg=BG); fit_window(p,420,260)
        f=ttk.Frame(p,padding=16); f.pack(fill='both',expand=True)
        ttk.Label(f,text='Test connection',style='Heading.TLabel').pack(anchor='w')
        ttk.Label(f,text='Sends a tiny request with no personal data.',style='Muted.TLabel').pack(anchor='w',pady=(2,10))
        for profile in self.profiles(): ttk.Button(f,text='Test '+profile['name'],command=lambda x=profile:(p.destroy(),self.start('test',only=x))).pack(fill='x',pady=3)
        if not self.profiles(): ttk.Label(f,text='Connect AI and enable a model first.').pack(anchor='w')
