"""Write one local result per completed battle. The UI never opens the game."""
from mod_paths import ASSETS
import csv
import json
import os
from pathlib import Path
from secrets import token_hex
import subprocess
import sys


def clock(frame):
    return '%02d:%02d'%divmod(int(frame)//60,60)


def columns(title,spec):
    return dict(label=title,cols=[part.split('=') for part in spec.split()])


VIEWS=[
    columns('部隊戰績','name=部隊 off=傷將≈ sold=傷兵≈ hp_taken=主將失血 hp_healed=主將回血 men_lost=兵損 men_joined=補入 men_remaining=餘兵 hp_end=末見體力 notes=備註'),
    columns('傷害來源','name=部隊 hit_officer_skill=確定傷將 hit_officer_contact=推算傷將 hit_soldier_skill=確定傷兵 hit_soldier_contact=推算傷兵 musou=無雙 special=特殊技 notes=備註'),
    columns('兵力變動','name=部隊 men_entered=入編 men_joined=補入 men_other=其他增兵 men_lost=兵損 men_left=離隊 men_remaining=餘兵 men_sent=派出 men_marching=在途 men_march_lost=途中損失 men_march_unknown=去向不明'),
    columns('將領體力','name=部隊 hp_start=初始 hp_taken=失血 hp_healed=回血 hp_end=末見 deputy_hp_taken=副將失血 deputy_hp_healed=副將回血 start=入場 end=末見 deputies=副將'),
    columns('攻擊者','name=部隊 hit_officer_chief=主將傷將 hit_officer_deputy=副將傷將 hit_officer_men=士兵傷將 hit_officer_mixed=混編傷將 hit_soldier_chief=主將傷兵 hit_soldier_deputy=副將傷兵 hit_soldier_men=士兵傷兵 hit_soldier_mixed=混編傷兵')
]


def number(x):
    if x is None:return '—'
    return f'{x:,.2f}'.rstrip('0').rstrip('.') if isinstance(x,float) else str(x)


def make_report(raw):
    from campaign import name,DEPUTY_NAMES,ROLES
    entry=raw['rows']
    def team(t):
        chief=raw['commanders'][t]
        result=next((r['name'] for r in entry if r['id']==chief and r['side']==t),None)
        return result+'軍' if result else ('我軍','敵軍')[t]
    sides=[team(0),team(1)]
    absent=set(raw.get('issues',[]))
    ordered=sorted(entry,key=lambda r:(r['group']!='field',r['side'],r['id']!=raw['commanders'][r['side']],r['id'],r['first_frame']))
    rows=[]
    for item in ordered:
        r=dict(item)
        if 'hits' not in absent:
            for k in ('officer','soldier'):
                for label in ('','_contact','_skill','_chief','_deputy','_men','_mixed'):
                    r.setdefault('hit_'+k+label,0.)
            r.update(off=r['hit_officer'],sold=r['hit_soldier'])
        r.update(start=clock(r['first_frame']),end=clock(r['last_frame']))
        notes=[]
        if r['id']==raw['commanders'][r['side']]:notes.append('主帥')
        if r.get('note'):notes.append(r['note']+'後')
        if r.get('closed'):notes.append(r['closed']+'前')
        if r.get('hp_deaths'):notes.append('主將敗退')
        elif not r.get('closed') and r['last_frame']+120<raw['last_sample']:notes.append('已離場')
        if r['group']=='support':notes.append('支援')
        if r['group']=='fort':notes.append('守軍')
        r['notes']=notes
        deputy_names=[]
        for p in r.get('deputy_hp',()):
            role=p['role']
            deputy_names.append(name(role) if role in ROLES else DEPUTY_NAMES.get(role,'副將'))
        r['deputies']='、'.join(deputy_names) or None
        rows.append(r)
    a,b=sides
    before,after,m=raw['opening'],raw['remaining'],raw['morale']
    u=raw['unattributed']
    headline=f"{raw['title']}　{sides[raw['result']]}勝利"
    legend=f"戰役 {raw['scene']}　 /　{raw['started'].replace('T',' ')}　 /　{clock(raw['frame'])}"
    summary=f'{a} {before[0]:,} → {after[0]:,} 人　　{b} {before[1]:,} → {after[1]:,} 人　　最後士氣 {m[0]} 比 {m[1]}'
    scope=('每人滿體力按 1,000 計。傷將與傷兵包含推算值。另有未歸屬的武將傷害 '
           +number(u.get('hit_officer',0))+'、士兵傷害 '+number(u.get('hit_soldier',0))+'，未分配給各隊。')
    if raw['first_frame']>120:scope+=' 本次從 '+clock(raw['first_frame'])+' 開始記錄。'
    if absent:scope+=' 部分記錄中斷，請查看備註。'
    notes=[
        '傷將含對副將的傷害。每名受擊者按自己的滿體力換算，1,000 點約等於一條血，不能換算成擊殺人數。',
        '可確認的計策與技能按實際結算記錄。一般攻擊僅在前後兩次採樣均有唯一攻擊部隊時推算。多人混戰、資料缺失及視角切換可能無法歸屬或漏計。混編代表同一部隊內無法再拆分。',
        '離間按施計者計一次。無雙和特殊技次數包括副將。受傷與恢復以結算後體力為準。未驗證的退場保留最後可見體力。',
        '入編含開場、增援和轉入的整隊。補入只記抵達後歸隊的士兵。在途、途中損失與去向不明另列。離隊含調走、換將或撤離，與兵損分開。',
        '各隊統計始於首次入場。總兵數不含據點守軍。玩家角色不在指揮面板的獨立部隊統計內。'
    ]
    if absent:
        terms=dict(soldiers='兵員',health='體力',hits='傷害',skills='技能')
        notes.insert(0,'有缺漏的類別包括'+'、'.join(terms.get(k,k) for k in sorted(absent))+'。')
    return dict(title=headline,legend=legend,summary=summary,scope=scope,teams=sides,rows=rows,notes=notes,views=VIEWS)


def save_report(base,raw):
    """Keep the exact ledger even if a separate display or export fails."""
    root=Path(base)/'BattleReports'
    root.mkdir(parents=True,exist_ok=True)
    stem=raw['started'].replace('-','').replace(':','').replace('T','-')+'-'+str(raw['scene'])+'-'+(raw.get('report_id') or token_hex(5))
    path=root/(stem+'.json')
    def save(p,s):
        tmp=p.with_suffix(p.suffix+'.tmp')
        tmp.write_text(s,encoding='utf-8')
        os.replace(tmp,p)
    save(path,json.dumps(raw,ensure_ascii=False,allow_nan=False,indent=2))
    report=make_report(raw)
    # Save the display document too. Reopening a result must not depend on
    # which officers or custom names remain installed at a later date.
    save(path,json.dumps(dict(raw,report=report),ensure_ascii=False,allow_nan=False,indent=2))
    labels={}
    for v in VIEWS:
        for k,t in v['cols']:labels.setdefault(k,t)
    with path.with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as out:
        wr=csv.writer(out)
        wr.writerow(['陣營','席位',*labels.values()])
        for r in report['rows']:
            def cell(v):
                if isinstance(v,list):return '、'.join(v)
                if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')):return "'"+v
                return round(v,4) if isinstance(v,float) else v
            wr.writerow([cell(report['teams'][r['side']]),r['id'],*(cell(r.get(k)) for k in labels)])
    template=(ASSETS/'battle_report.html').read_text('utf8')
    save(path.with_suffix('.html'),template.replace('DATA_PLACEHOLDER',
         json.dumps(report,ensure_ascii=False,allow_nan=False).replace('<',r'\u003c')))
    return path


def publish_results(base,raw):
    path=save_report(base,raw)
    py=Path(sys.executable).with_name('pythonw.exe')
    if not py.exists():py=Path(sys.executable)
    subprocess.Popen([str(py),'-B',str(Path(__file__).resolve()),'--show',str(path)],
                     cwd=str(base),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def window(root,path,doc):
    import tkinter as tk
    from tkinter import ttk
    bg='#13242c'
    fg='#f4efdb'
    gold='#e6c280'
    root.title('SM5　戰役結算　·　'+doc['title'])
    root.configure(bg=bg)
    sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
    w,h=min(1220,sw-48),min(770,sh-80)
    root.geometry(f'{w}x{h}+{(sw-w)//2}+{(sh-h)//2-10}')
    root.minsize(min(w,720),min(h,440))
    face='Microsoft JhengHei UI'
    font=(face,10)
    top=tk.Frame(root,bg=bg)
    top.pack(fill='x',padx=18,pady=(12,0))
    tk.Label(top,text=doc['title'],bg=bg,fg=gold,font=(face,18,'bold')).pack(side='left')
    tk.Label(top,text=doc['legend'],bg=bg,fg=fg,font=font).pack(side='right')
    tk.Label(root,text=doc['summary'],bg=bg,fg=fg,font=(face,11),anchor='w').pack(fill='x',padx=18,pady=(2,10))
    bar=tk.Frame(root,bg=bg)
    bar.pack(fill='x',padx=18)
    footer=tk.Frame(root,bg=bg)
    footer.pack(side='bottom',fill='x',padx=18,pady=(4,10))
    def button(parent,text,cmd,side='left'):
        b=tk.Button(parent,text=text,relief='flat',bd=0,command=cmd,padx=11,pady=5,bg='#30454f',fg=fg,
                    font=font,activebackground=gold,activeforeground=bg,cursor='hand2')
        b.pack(side=side,padx=(0,5))
        return b
    button(footer,'關閉  Esc',root.destroy,'right')
    button(footer,'開啟記錄資料夾',lambda:os.startfile(str(path.parent)),'right')
    button(footer,'完整戰報',lambda:os.startfile(str(path.with_suffix('.html'))),'right')
    note=tk.Label(footer,text='點欄名排序　·　自動保存 HTML、CSV、JSON',fg=fg,bg=bg,font=font)
    note.pack(side='left')
    hint=tk.Label(root,text=doc['scope'],bg=bg,fg=gold,font=font,justify='left',anchor='w',wraplength=w-44)
    hint.pack(side='bottom',fill='x',padx=18,pady=5)
    body=tk.Frame(root,bg=bg)
    body.pack(fill='both',expand=True,padx=18,pady=(8,0))
    style=ttk.Style(root)
    style.theme_use('clam')
    style.configure('Treeview',background='#fdfcf6',fieldbackground='#fdfcf6',rowheight=29,
                    font=font,borderwidth=0,foreground='#182d35')
    style.configure('Treeview.Heading',font=(face,10,'bold'),background='#dcd9c7',foreground=bg,padding=5)
    style.map('Treeview',background=[('selected','#36586a')],foreground=[('selected','white')])
    grid=ttk.Treeview(body,show='headings',selectmode='browse')
    sy=ttk.Scrollbar(body,orient='vertical',command=grid.yview)
    sx=ttk.Scrollbar(body,orient='horizontal',command=grid.xview)
    grid.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
    body.columnconfigure(0,weight=1)
    body.rowconfigure(0,weight=1)
    sy.grid(row=0,column=1,sticky='ns')
    sx.grid(row=1,column=0,sticky='ew')
    grid.grid(row=0,column=0,sticky='nsew')
    grid.tag_configure('0',background='#eff6fa',foreground='#204967')
    grid.tag_configure('1',background='#fff4ea',foreground='#7f3629')
    state=[-1,0,'',False]
    def draw():
        team,m,k,rev=state
        columns=doc['views'][m]['cols']
        viewbutton.config(text=doc['views'][(m+1)%len(doc['views'])]['label']+'  ›')
        for j,b in enumerate(tabs):b.config(bg=gold if team==j-1 else '#30454f',fg=bg if team==j-1 else fg)
        data=[r for r in doc['rows'] if team==-1 or r['side']==team]
        if k:
            data=sorted([r for r in data if r.get(k)!=None],key=lambda r:r[k],reverse=rev)+[r for r in data if r.get(k)==None]
        grid.delete(*grid.get_children())
        grid['columns']=[key for key,title in columns]
        for key,t in columns:
            size=170 if key=='name' else 160 if key in ('notes','deputies') else max(79,19*len(t)+16)
            grid.column(key,width=size,minwidth=size,anchor='w' if key in ('name','notes','deputies') else 'e')
            grid.heading(key,text=t+(' ▾' if rev else ' ▴')*(k==key),command=lambda c=key:order(c))
        for r in data:
            def value(key):
                if key=='name':return doc['teams'][r['side']]+'   '+r['name']
                if key=='notes':return '、'.join(r[key])
                return number(r.get(key))
            grid.insert('','end',values=[value(key) for key,t in columns],tags=(str(r['side']),))
        grid.xview_moveto(0)
        grid.yview_moveto(0)
    def switch(t):
        state[0]=t
        draw()
    def mode():
        state[1]=(state[1]+1)%len(doc['views'])
        state[2]=''
        draw()
    def order(k):
        state[3]=not state[3] if state[2]==k else k!='name'
        state[2]=k
        draw()
    tabs=[button(bar,t,lambda v=i-1:switch(v)) for i,t in enumerate(['雙方',*doc['teams']])]
    viewbutton=button(bar,'',mode,'right')
    root.bind('<Escape>',lambda _:root.destroy())
    root.bind('<Configure>',lambda ev:hint.configure(wraplength=max(300,ev.width-44)) if ev.widget==root else None)
    draw()
    return grid,tabs,viewbutton


def show(path):
    import tkinter as tk
    root=tk.Tk()
    root.withdraw()
    window(root,path,json.loads(path.read_text('utf8'))['report'])
    root.deiconify()
    root.attributes('-topmost',True)
    root.after(1200,lambda:root.attributes('-topmost',False))
    root.mainloop()


if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1]=='--show':
    path=Path(sys.argv[2])
    try:show(path)
    except Exception:
        if path.with_suffix('.html').exists():os.startfile(str(path.with_suffix('.html')))
        else:raise
