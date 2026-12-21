"""Officer creation and global profile editing for F6 and the launcher."""
import tkinter as tk
from tkinter import ttk,messagebox
from campaign import name,ROLES
from personality import GOLD as GOLD_TAGS,description,SIGNATURES,TIER
from editor import DARK,GOLD,LINE,PANE,SEL,SOFT,TEAL,TEXT,RED
import custom_generals as lib
import officer_edits as edits
from skills import SKILL_TYPES
import specialties

FONT='Microsoft YaHei UI'
FIELD='#14292f'
INK='#0f2226'
W,H=742,402
CATEGORIES=('全部武將','本關武將','無雙武將','一般武將','三國志14','自創武將','已修改')

def origin(role):
    if role in lib.PROFILES:return '自創武將'
    if role in lib.OFFICERS:return '三國志14'
    return '無雙武將' if role<41 else '一般武將'

def font(n=13,b=False):return (FONT,-n,'bold' if b else 'normal')

def label(parent,x,y,w,h,s,col=TEXT,size=13,bold=False,anchor='w'):
    widget=tk.Label(parent,text=s,font=font(size,bold),fg=col,bg=parent['bg'],
                    bd=0,padx=0,pady=0,anchor=anchor,justify='left')
    widget.place(x=x,y=y,width=w,height=h)
    return widget

def button(parent,x,y,w,h,s,fn,accent=False):
    b=tk.Button(parent,text=s,command=fn,font=font(13,accent),fg=INK if accent else TEXT,
                 bg=GOLD if accent else PANE,activebackground=TEAL,activeforeground=INK,
                 bd=0,highlightthickness=0,cursor='hand2',disabledforeground='#779094')
    b.place(x=x,y=y,width=w,height=h)
    return b

def listbox(parent,x,y,w,h):
    box=tk.Listbox(parent,bg=FIELD,fg=TEXT,selectbackground=SEL,selectforeground=GOLD,
                   font=font(14),highlightthickness=1,highlightbackground=LINE,highlightcolor=TEAL,
                   activestyle='none',bd=0,exportselection=False)
    scroll=ttk.Scrollbar(parent,command=box.yview)
    box.configure(yscrollcommand=scroll.set)
    box.place(x=x,y=y,width=w-16,height=h)
    scroll.place(x=x+w-16,y=y,width=16,height=h)
    return box

def entry(parent,x,y,w,var):
    ed=tk.Entry(parent,textvariable=var,bg=FIELD,fg=TEXT,insertbackground=GOLD,selectbackground=SEL,
                disabledbackground=FIELD,disabledforeground=TEXT,highlightthickness=1,highlightbackground=LINE,
                highlightcolor=TEAL,bd=0,font=font(15,True))
    ed.place(x=x,y=y,width=w,height=29)
    return ed

class Creator:
    def __init__(self,editor,selected=None):
        # A panel already running during installation still has the old catalog loaded.
        if not hasattr(lib,'ORDINARY_LOOKS'):raise ValueError('武將編輯已更新，請重啟軍令及遊戲')
        self.editor=editor
        self.win=w=tk.Toplevel(editor.host.cv.winfo_toplevel())
        w.withdraw()
        w.title('軍令  ·  武將編輯')
        w.configure(bg=DARK)
        w.resizable(False,False)
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.bind('<Escape>',lambda e:self.close())
        self.current=None
        self.saved=None
        self.signature=None
        self.tags=[]
        self.saved_draft=None
        self.page=0
        self.loading=False
        self.title=label(w,16,9,166,28,'武將名冊',GOLD,17,True)
        self.new_button=button(w,15,46,156,31,'＋  建立新武將',self.new,True)
        self.category=tk.StringVar(w,value=CATEGORIES[0])
        self.filter=ttk.Combobox(w,textvariable=self.category,values=CATEGORIES,
                                 state='readonly',height=len(CATEGORIES),font=font(14))
        self.filter.place(x=15,y=86,width=156,height=27)
        self.query=tk.StringVar(w)
        label(w,15,119,35,29,'姓名',SOFT,13)
        self.find=entry(w,50,119,121,self.query)
        self.list=listbox(w,15,155,156,230)
        self.list.bind('<<ListboxSelect>>',self.pick)
        for v in (self.query,self.category):v.trace_add('write',lambda *_:self.refresh(self.current))
        tk.Frame(w,bg=LINE).place(x=185,y=12,width=1,height=378)
        self.heading=label(w,202,9,229,32,'',TEXT,17,True)
        self.copy_button=button(w,443,10,92,29,'複製為新將',self.clone)
        self.reset_button=button(w,542,10,88,29,'恢復預設',self.reset)
        self.close_button=button(w,637,10,89,29,'返回',self.close)
        self.info=tk.Frame(w,bg=DARK)
        self.traits=tk.Frame(w,bg=DARK)
        self.tactics=tk.Frame(w,bg=DARK)
        self.person=tk.StringVar(w)
        self.look=tk.StringVar(w)
        self.skill=tk.StringVar(w)
        self.numbers=[tk.StringVar(w) for _ in range(4)]
        self.values=[tk.IntVar(w,value=60) for _ in range(4)]
        self.sliders=[]
        self.edits=[]
        self.choices=[('無雙' if i<41 else '一般')+'  ·  '+name(i) for i in lib.LOOKS]
        self.base_button=button(w,202,49,112,30,'基本資料',lambda:self.switch(0))
        self.tag_button=button(w,320,49,110,30,'個性',lambda:self.switch(1))
        self.tactic_button=button(w,436,49,94,30,'戰法',lambda:self.switch(2))
        self.total=label(w,536,49,190,30,'',SOFT,13,False,'e')
        self.basics()
        self.trait_picker()
        self.tactic_note=label(self.tactics,0,0,524,29,'',TEAL,13,True)
        self.tactic_rows=[label(self.tactics,0,31+36*j,524,35,'',TEXT,13) for j in range(6)]
        for row in self.tactic_rows:row.configure(wraplength=518)
        self.message=label(w,202,345,364,44,'',SOFT,12)
        self.message.configure(wraplength=360)
        self.commit=button(w,574,349,152,36,'建立並選用',self.accept,True)
        for i,(v,n) in enumerate(zip(self.numbers,self.values)):
            n.trace_add('write',lambda *_,k=i:self.from_slider(k))
            v.trace_add('write',lambda *_,k=i:self.from_number(k))
        for v in [self.person,self.skill,self.look]:
            v.trace_add('write',self.validate)
        self.refresh(selected)
        self.select(selected if selected in ROLES else None)

    def basics(self):
        p=self.info
        self.name_label=label(p,0,0,154,23,'姓名  ·  1 至 3 個漢字',SOFT,12)
        label(p,173,0,210,23,'外觀  ·  武器與動作隨外觀',SOFT,12)
        label(p,396,0,125,23,'特殊技',SOFT,12)
        self.namebox=entry(p,0,26,156,self.person)
        self.appearance=ttk.Combobox(p,textvariable=self.look,values=self.choices,
                                      state='readonly',height=12,font=font(14))
        self.appearance.place(x=173,y=26,width=206,height=29)
        self.special=ttk.Combobox(p,textvariable=self.skill,values=lib.FAMILIES,
                                  state='readonly',height=5,font=font(14))
        self.special.place(x=396,y=26,width=128,height=29)
        for i,(tag,text) in enumerate(zip('統勇智魅',('統率士兵','個人武力','謀略支援','激勵友軍'))):
            y=66+i*37
            label(p,0,y,26,32,tag,GOLD,18,True)
            label(p,31,y,82,32,text,SOFT,12)
            v=self.numbers[i]
            bar=tk.Scale(p,from_=1,to=100,resolution=1,orient='horizontal',showvalue=False,
                         sliderlength=17,width=12,bd=0,highlightthickness=0,bg=TEAL,troughcolor=PANE,
                         activebackground=GOLD,variable=self.values[i])
            bar.place(x=112,y=y+5,width=327,height=23)
            self.sliders.append(bar)
            box=tk.Spinbox(p,from_=1,to=100,textvariable=v,font=font(14,True),justify='center',
                           highlightthickness=1,bd=0,highlightcolor=TEAL,highlightbackground=LINE,
                           insertbackground=TEAL,disabledbackground=FIELD,disabledforeground=TEXT,
                           fg=TEXT,bg=FIELD,buttonbackground=SOFT)
            box.place(x=450,y=y+2,width=74,height=28)
            self.edits.append(box)
        self.summary=label(p,0,218,524,27,'',TEAL,13,True)

    def from_slider(self,i):
        if not self.loading:self.numbers[i].set(str(self.values[i].get()))

    def from_number(self,i):
        # A text field may be empty between backspace and the next digit.
        # A Scale rejects that intermediate value when its variable is shared.
        text=self.numbers[i].get()
        if text.isdecimal() and len(text)<=3 and 1<=int(text)<=100:
            if self.values[i].get()!=int(text):self.values[i].set(int(text))
        self.validate()

    def trait_picker(self):
        p=self.traits
        self.search=tk.StringVar(self.win)
        label(p,0,0,51,29,'搜尋',SOFT,13)
        self.search_box=entry(p,46,0,134,self.search)
        self.available=listbox(p,0,37,180,204)
        self.available.bind('<<ListboxSelect>>',lambda e:self.preview())
        self.available.bind('<Double-Button-1>',lambda e:self.change_tag())
        self.available.bind('<Return>',lambda e:self.change_tag())
        self.search.trace_add('write',lambda *a:self.options())
        self.trait_note=label(p,198,0,320,24,'',SOFT,12)
        self.pills=[button(p,198+n%3*110,31+n//3*36,104,30,'',lambda k=n:self.remove(k))
                    for n in range(6)]
        self.tag_title=label(p,198,106,320,24,'',GOLD,14,True)
        self.explanation=label(p,198,131,324,60,'',TEXT,13)
        self.explanation.configure(wraplength=320,anchor='nw')
        self.add_button=button(p,198,196,145,33,'加入個性',self.change_tag)
        self.legend=label(p,348,196,174,33,'',GOLD,12,False,'e')

    def show(self):
        w=self.win
        root=w.master
        x=max(0,min(root.winfo_rootx()+10,w.winfo_screenwidth()-W-20))
        y=max(0,min(root.winfo_rooty(),w.winfo_screenheight()-H-74))
        w.geometry(f'{W}x{H}+{x}+{y}')
        w.attributes('-topmost',True)
        w.deiconify()
        w.lift()
        w.grab_set()
        (self.list if self.current is not None else self.namebox).focus_force()

    def changed(self):
        return self.current is not None and self.profile()!=self.saved

    def discard(self):
        return not self.changed() or messagebox.askyesno(
            '編輯武將','放棄'+name(self.current)+'尚未儲存的修改？',parent=self.win,default='no')

    def close(self,*,battle_started=False):
        if not battle_started and not self.discard():return
        self.editor.dialog=None
        self.win.destroy()

    def refresh(self,selected=None):
        group=self.category.get()
        q=self.query.get().strip()
        used=self.editor.plan.occupied
        def match(r):
            if q and q not in name(r) and q not in (ROLES[r][1] or ''):return False
            if group=='本關武將':return r in used
            if group=='已修改':return edits.modified(r)
            return group=='全部武將' or group==origin(r)
        self.ids=sorted((r for r in ROLES if match(r)),
                        key=lambda r:(r not in lib.PROFILES,TIER.get(r,6),-r if r in lib.PROFILES else r))
        self.list.delete(0,tk.END)
        for idx,r in enumerate(self.ids):
            rank=f'T{TIER[r]}' if r in TIER else '自創' if r in lib.PROFILES else '一般'
            self.list.insert(tk.END,f' {rank}  {name(r)}'+('  · 在場' if r in used else ''))
            if edits.modified(r):self.list.itemconfigure(idx,fg=TEAL)
            if selected==r:
                self.list.selection_set(idx)
                self.list.activate(idx)
                self.list.see(idx)
        self.title.configure(text=f'武將名冊  {len(self.ids)}')

    def pick(self,event=None):
        idx=self.list.curselection()
        if idx and self.ids[idx[0]]!=self.current:
            if self.discard():self.select(self.ids[idx[0]])
            else:self.refresh(self.current)

    def new(self):
        if not self.discard():return
        if self.current is None:self.saved_draft=self.data()
        self.refresh()
        self.select(None)
        self.namebox.focus_set()

    def clone(self):
        if self.current is None:return
        draft=self.data()
        draft['name']=''
        draft['labels']=[t for t in self.tags if t in lib.tags()]
        if draft['look'] is None:
            from campaign import read_record
            table=read_record(8)
            kit=lib.kit(table,self.current)
            draft['look']=next((r for r in lib.LOOKS if lib.kit(table,r)==kit),lib.LOOKS[0])
        self.saved_draft=draft
        self.refresh()
        self.select(None)
        self.namebox.focus_set()

    def profile(self):
        index=self.appearance.current()
        look=lib.LOOKS[index] if 0<=index<len(lib.LOOKS) else None
        if self.current==look:look=None
        return dict(look=look,
                    stats=[int(v.get()) if v.get().isdecimal() and len(v.get())<=3 else 0 for v in self.numbers],
                    labels=list(self.tags))

    def data(self):
        return dict(self.profile(),name=self.person.get().strip(),skill=self.skill.get())

    def select(self,role):
        if self.current is None and role is not None and self.appearance.current()>=0:
            self.saved_draft=self.data()
        self.current=role
        self.signature=SIGNATURES.get(role)
        self.saved=edits.get(role) if role is not None else None
        self.fill(self.saved if self.saved is not None else self.saved_draft or dict(
            name='',look=lib.LOOKS[0],stats=[60]*4,skill='強襲',labels=[]))
        self.switch(0)

    def reset(self):
        if self.current is None:return
        self.fill(edits.get(self.current,original=True))
        if self.changed():self.message.configure(text='已載入原始設定，按「儲存修改」後才會套用。',fg=GOLD)

    def fill(self,data):
        self.loading=True
        role=self.current
        creating=role is None
        self.new_button.configure(text='繼續建立' if not creating and self.saved_draft and
                                  self.saved_draft['name'] else '＋  建立新武將')
        self.heading.configure(text='建立新武將' if creating else name(role)+'  ·  '+origin(role))
        self.name_label.configure(text='姓名  ·  1 至 3 個漢字' if creating else '姓名')
        self.person.set(data['name'] if creating else name(role))
        self.namebox.configure(state='normal' if creating else 'disabled')
        choices=self.choices+(['原有外觀與武器'] if not creating and role<326 else [])
        self.appearance.configure(values=choices)
        self.appearance.current(lib.LOOKS.index(data['look']) if data['look'] is not None else len(self.choices))
        self.skill.set(data['skill'] if creating else SKILL_TYPES[role])
        self.special.configure(state='readonly' if creating else 'disabled')
        self.tags=list(data['labels'])
        self.trait_note.configure(text='首項為專屬個性，其餘點選可移除' if self.signature else
                                  '已選個性  ·  可留空，點選可移除')
        self.legend.configure(text='金色為金個性'+('  ·  ◆ 有戰法' if creating or role in lib.PROFILES else ''))
        for v,n in zip(self.numbers,data['stats']):v.set(str(n))
        self.copy_button.configure(state='disabled' if creating else 'normal')
        self.loading=False
        self.search.set('')
        self.validate()

    def switch(self,page):
        self.page=page
        for i,(f,b) in enumerate(((self.info,self.base_button),(self.traits,self.tag_button),
                                  (self.tactics,self.tactic_button))):
            if i==page:f.place(x=202,y=90,width=525,height=249)
            else:f.place_forget()
            b.configure(fg=GOLD if page==i else TEXT,bg=SEL if page==i else PANE)
        self.validate()

    def show_tactics(self,entry,valid):
        from personality import preview_tactics
        custom=self.current is None or self.current in lib.PROFILES
        if custom:
            source=specialties.custom_tactic_source(entry['labels'])
            note=('個性戰法取自「'+source+'」  ·  只取首項有戰法的個性' if source else
                  '未選有戰法的個性，可在「個性」頁選擇 ◆ 標記的項目')
        else:note='保留原將戰法，數值依四維調整'
        self.tactic_note.configure(text='戰法預覽  ·  '+note)
        lines=preview_tactics(self.current,entry['stats'],entry['labels']) if valid else ('請先確認四維數值。',)
        if not lines:lines=('目前沒有戰法。勇超過 75 可獲得「猛將」。',)
        for i,row in enumerate(self.tactic_rows):
            row.configure(text=lines[i] if i<len(lines) else '',fg=TEXT if i%2==0 else TEAL)

    def options(self,selected=None):
        q=self.search.get().strip()
        self.keys=sorted((t for t in lib.tags() if q in t),key=lambda t:(t not in GOLD_TAGS,t))
        self.available.delete(0,tk.END)
        for k,t in enumerate(self.keys):
            linked=(self.current is None or self.current in lib.PROFILES) and specialties.custom_tactic_source((t,))
            self.available.insert(tk.END,('  ✓  ' if t in self.tags else '      ')+t+('  ◆' if linked else ''))
            if t in GOLD_TAGS:self.available.itemconfigure(k,fg=GOLD)
        if self.keys:
            i=self.keys.index(selected) if selected in self.keys else 0
            self.available.selection_set(i)
            self.available.see(i)
        self.preview()

    def selected_tag(self):
        i=self.available.curselection()
        return self.keys[i[0]] if i else None

    def preview(self):
        t=self.selected_tag()
        self.tag_title.configure(text=t or '查無此個性',fg=GOLD if t in GOLD_TAGS else TEAL)
        self.explanation.configure(text=description(t,role=self.current) if t else '')
        self.add_button.configure(text='移除個性' if t in self.tags else '加入個性',state=(
            'normal' if t and (t in self.tags or len(self.tags)<6) else 'disabled'))

    def remove(self,k):
        if k<len(self.tags) and self.tags[k]!=self.signature:
            t=self.tags.pop(k)
            self.options(t)
            self.validate()

    def change_tag(self):
        t=self.selected_tag()
        if not t:return
        if t in self.tags:self.tags.remove(t)
        elif len(self.tags)<6:self.tags.append(t)
        self.options(t)
        self.validate()

    def validate(self,*args):
        if self.loading:return
        entry=self.data()
        self.total.configure(text='四維合計  '+str(sum(entry['stats']))+'  /  400')
        self.tag_button.configure(text='個性  '+str(len(self.tags))+' / 6')
        self.summary.configure(text='個性    '+('  ·  '.join(self.tags) or '無'))
        for n,b in enumerate(self.pills):
            on=n<len(self.tags)
            pinned=on and self.tags[n]==self.signature
            b.configure(text=('★ ' if pinned else '')+self.tags[n] if on else '—',
                        state='normal' if on and not pinned else 'disabled',
                        disabledforeground=GOLD if pinned else SOFT,bg=SEL if on else FIELD)
        valid=all(1<=n<=100 for n in entry['stats'])
        if self.page==2:self.show_tactics(entry,valid)
        self.reset_button.configure(state='normal' if self.current is not None and
                                    (self.changed() or edits.modified(self.current)) else 'disabled')
        if self.current is not None:
            changed=self.changed()
            used=self.current in self.editor.plan.occupied
            self.commit.configure(text='儲存修改' if changed else '已在劇本中' if used else '選用武將',
                                  state='normal' if valid and (changed or not used) else 'disabled')
            if not valid:
                self.message.configure(text='統、勇、智、魅各為 1 到 100 的整數',fg=RED)
            elif changed:
                self.message.configure(text='修改適用所有劇本。外觀只套用於戰場電腦武將，重啟軍令及遊戲後生效。',fg=GOLD)
            else:
                self.message.configure(text='可調整四維、通用個性及外觀。儲存修改不會變更部署。',fg=SOFT)
            return
        try:
            lib.validate(entry)
            if any(v['name']==entry['name'] for v in lib.PROFILES.values()):raise ValueError('名冊已有同名武將')
        except (ValueError,OSError) as e:
            self.message.configure(text=str(e),fg=RED if entry['name'] else SOFT)
            self.commit.configure(text='建立並選用',state='disabled')
            return
        self.message.configure(text='建立後可跨劇本選用。加入部隊後請另存部署。',fg=TEAL)
        self.commit.configure(text='建立並選用',state='normal')

    def accept(self):
        role=self.current
        try:
            if role is None:role=lib.update_catalog(self.data())
            elif self.changed():
                edits.save(role,self.profile(),self.saved)
                self.saved=edits.get(role)
                self.refresh(role)
                self.validate()
                if self.editor.chooser=='history':
                    e=self.editor
                    e.history_filter(e.hist_filter,e.hist_sort,e.hist_role)
                self.editor.draw()
                self.message.configure(text='已儲存'+name(role)+'的設定。請重啟軍令及遊戲以套用至戰場。',fg=TEAL)
                return
        except (OSError,ValueError) as e:
            self.message.configure(text=str(e),fg=RED)
            return
        if role in self.editor.plan.occupied:return
        self.close()
        self.editor.select_custom(role)
        self.editor.draw()
